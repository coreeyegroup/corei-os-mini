/* Stages 3–7 screens: Signals, Strategies, Risk, Portfolio, Orders — each in the same StageShell. Panels live beside:
 * Stage 3 in SignalLibrary.tsx, the Stage 4 desk in StrategyDesk.tsx, the decision flow and execution policy in
 * ExecutionFlow.tsx, Stage 8 and the 0.45 additions in TradingExtras.tsx.
 * Why: the trading core (signals → risk → orders → portfolio) is visible and controllable step by step, with the
 * reason for every refusal on screen.
 * Purpose: each stage's Overview / Work / Monitor / Configure sections over /api/trading.
 * Must never: decide anything itself (the backend decides; these screens show and ask). */
import { RiskProfiles } from './Governance';
import { RunsLine } from './Readiness';
import { SettingsPane as ProofSettings } from './Cockpit';
import FormulaProof from './FormulaProof';
import { StrategyCockpit, StrategyIntelSettings, StrategyLeaderboard, StrategyPortfolio } from './StrategyIntel';
import { LimitOptions, RiskApprovals, RiskAttribution, RiskBrokersLiquidity, RiskCases, RiskCockpit, RiskConcentration, RiskCorrelation, RiskExplain, RiskHealth, RiskModels, RiskPlaybooks, RiskProfileBudgets, RiskReports, RiskSettings, RiskSpan, RiskStates, RiskUtilisation, RiskWhatIf } from './RiskIntel';
import { PaperAccounts } from './PaperAccounts';
import { openWorkflow } from './StrategyWorkflow';
import { StrategyLibrary } from './StrategyLibrary';
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { api, Choice, Field, StrategyRegistry, StrategyDeployments } from './Configuration';
import { useViewVisible } from './visibility';
import FloatingWindow from './FloatingWindow';
import { EvidenceFields, evidenceBody, evidenceReady } from './Evidence';
import StageShell, { DeploymentFilter, ago, key, Kpis, money, Msg, num, pill, Reasons, statePill, useData, when, type Ctx, type Row, type Section } from './StageShell';
import { useRecordField } from './workspaceLinks';
import { useAccountView, openAccountView, useDeploymentFocus, goto, openOrder, openOrderRisk, clearRiskOrder, useRiskOrder, useOrderFocus, clearOrderFocus, takeTicketScope, saveTicketDraft, watchTicketScope, useScanEvidence, STUDIO_REDIRECTS } from './nav';
import GraphWorkbench from './calc/GraphWorkbench';
import { AlgoBlotter, AlgoTicket } from './ExecutionAlgos';
import { AlgorithmEquations, BlendEditor, Formulas, ResearchAll, SignalBoardLive, SignalCorrelation, SignalDashboard, SignalExplain, SignalFlips, SignalLibrary, SignalResearch, SignalTimeframes } from './SignalLibrary';
import { DecisionFlow, DecisionQueue, ExecutionPolicies } from './ExecutionFlow';
import ResearchCampaigns from './ResearchCampaigns';
import { BacktestCompare, StrategyDashboard } from './StrategyDesk';
import { Allocation, Attribution, BrokerBook, Connections, CopyTrading, Drift, Optimise, Routing, Stress, Table, Unknown, VarMargin, Waiting } from './TradingExtras';
import { utcShort } from './userSettings';
import { splitSource } from './source';

/* ---------- shared ---------- */

function Lists() {
  const [accounts] = useData<Row>('config/accounts', 0), [instruments] = useData<Row>('config/instruments', 0);
  const [strategies] = useData<Row>('config/strategies', 0), [deployments] = useData<Row>('config/deployments', 0);
  const [desks] = useData<Row>('trading/desks', 0), [providers] = useData<Row>('config/providers', 0), [users] = useData<Row>('admin/users', 0);   // users: administrators only
  return { accounts: accounts?.items ?? [], instruments: instruments?.items ?? [], strategies: strategies?.items ?? [], deployments: deployments?.items ?? [],
    desks: desks?.items ?? [], providers: providers?.items ?? [], users: users?.items ?? [],
    ticketListsReady: !!accounts && !!instruments };
}
const depName = (d: Row) => `${d.strategy_code} v${d.version_number} · ${d.instrument_symbol} · ${d.account_code}`;

const SETTING_LABEL: Record<string, [string, string]> = {
  runtime_enabled: ['Strategy runtime on', 'Off: deployments are not evaluated (Run now still works)'],
  max_quote_age_seconds: ['Max price age (seconds)', 'A signal is refused when the last price is older'],
  max_spread_atr_pct: ['Max spread (% of ATR)', 'A signal is refused when the spread is wider than this share of the ATR'],
  block_on_event: ['Refuse near high-impact events', 'Events in the calendar for the instrument\'s currencies, ±30 minutes'],
  min_strength: ['Minimum signal strength (0–100)', 'Weaker signals are refused'],
  decision_mode: ['Decision', 'Latest signal wins, or several agreeing signals are needed'],
  agree_count: ['Agreeing signals needed', 'With "agree": how many in a row'],
  paper_slippage_ticks: ['Paper slippage (ticks)', 'Paper fills pay this many ticks beyond the bid / ask'],
  default_capital: ['Default estimate capital', 'Starting equity COREI assumes for a broker account without its own amount (account currency)'],
  pre_check_orders: ['Pre-check real orders at the broker', 'MT5 order_check (margin, volume, price, trading rules) before every real order'],
  live_four_eyes: ['Four-eyes on LIVE accounts', 'A second Risk approver releases the order before it goes to the broker'],
  broker_magic: ['MT5 magic number', 'Marks COREI\'s positions and deals in the terminal (reconciliation counts only these)'],
  max_deviation_points: ['Max price deviation (points)', 'MT5 market orders may fill this far from the requested price'],
  broker_timeout_seconds: ['Broker answer timeout (seconds)', 'No answer in this time → the order is UNKNOWN and looked up by its tag'],
  unknown_check_seconds: ['Look-up interval (seconds)', 'How often working and UNKNOWN orders are looked up at the broker'],
  upstox_product: ['Upstox product', 'D delivery, I intraday, MTF margin trading'],
  recon_interval_minutes: ['Reconcile every (minutes)', 'Broker positions and deals against COREI\'s, per account with real orders or positions'],
  recon_qty_tolerance: ['Position tolerance', 'Differences up to this quantity are not a break'],
  recon_cash_tolerance: ['Cash tolerance', 'A balance difference up to this amount (account currency) is not a break'],
  recon_fee_tolerance_pct: ['Fee tolerance %', 'Broker charges within this % of the fee schedule (and at least 0.05) are not a break'],
  recon_confirm_minutes: ['Fill confirmation window (minutes)', 'A broker fill with no broker deal after this long is a break'],
  recon_kill_on_break: ['Stop the account on a position break', 'Engage the account kill switch when a position differs from the broker'],
  drift_min_trades: ['Drift: minimum trades', 'Closed trades before live results are compared with the backtest'],
  drift_tolerance_pct: ['Drift: tolerance %', 'Live worse than the backtest by more than this → DRIFT'],
  drift_action: ['Drift: action', 'What happens when a strategy drifts: an alert, or the risk engine pauses it (audited)'],
  drift_cusum_k: ['Drift: sequential test allowance (σ)', 'Shortfall per trade ignored, in standard deviations of the backtest trades (default 0.5)'],
  drift_cusum_h: ['Drift: sequential test alarm (σ)', 'Cumulative shortfall that counts as drift, in standard deviations (default 4)'],
  var_confidence: ['VaR confidence %', '90, 95, 97.5, 99 or 99.5'],
  var_timeframe: ['VaR horizon (bar)', 'D1 = 1-day VaR'],
  var_lookback_bars: ['VaR look-back (bars)', 'Past bars used for the historical simulation'],
  trading_day_timezone: ['Trading day time zone', 'IANA name, e.g. Asia/Kolkata, America/New_York, UTC'],
  trading_day_start: ['Trading day starts at (HH:MM)', 'Local time in that zone; daily loss counts from here'],
  firm_currency: ['Firm reporting currency', 'Firm-wide limits are counted in it, e.g. USD or INR'],
  permission_max_age_hours: ['Broker permission valid for (hours)', 'A LIVE order needs the broker’s word on trading no older than this'],
  realign_max_attempts: ['Realign attempts', 'Times in a row a deployment retries a decision that was not executed (0 = never)'],
};
const SETTING_CHOICES: Record<string, [string, string][]> = {
  decision_mode: [['LATEST', 'Latest signal wins'], ['AGREE', 'Agreeing signals needed']],
  drift_action: [['ALERT', 'Alert only (a person decides)'], ['PAUSE', 'Pause the strategy (a person resumes)']],
  live_four_eyes: [['MANUAL', 'Manual orders on LIVE'], ['ALL', 'Every LIVE order'], ['OFF', 'Off']],
  upstox_product: [['D', 'Delivery (D)'], ['I', 'Intraday (I)'], ['MTF', 'Margin trading (MTF)']],
  var_confidence: [['90', '90%'], ['95', '95%'], ['97.5', '97.5%'], ['99', '99%'], ['99.5', '99.5%']],
  var_timeframe: [['D1', 'One day'], ['H4', 'Four hours'], ['H1', 'One hour'], ['M30', '30 minutes'], ['M15', '15 minutes']],
};

function SettingsForm({ fields, canEdit, intro }: { fields: string[]; canEdit: boolean; intro?: string }) {
  const [data, error, reload] = useData<Row>('trading/settings', 0);
  const [f, setF] = useState<Row | null>(null), [reason, setReason] = useState(''), [msg, setMsg] = useState(''), [err, setErr] = useState('');
  useEffect(() => { if (data) setF(data); }, [data]);
  if (!f) return <Msg error={error} />;
  const save = async (e: FormEvent) => {
    e.preventDefault();
    // An empty text box means "not set" (null, left unchanged), never an empty string; currency codes in capitals.
    const value = (k: string) => f[k] === '' ? null : k === 'firm_currency' && typeof f[k] === 'string' ? f[k].trim().toUpperCase() : f[k];
    try { await api('trading/settings', 'PUT', { ...Object.fromEntries(Object.keys(SETTING_LABEL).filter(k => f[k] !== undefined).map(k => [k, value(k)])), version: f.version, reason }); setMsg('Saved.'); setErr(''); setReason(''); reload(); }
    catch (x) { setErr((x as Error).message); }
  };
  return <form className="cfg-form" onSubmit={save}>
    {intro && <p className="cfg-note">{intro}</p>}
    {fields.map(k => { const [label, hint] = SETTING_LABEL[k]; const v = f[k];
      return typeof v === 'boolean' ? <label key={k} title={hint}><input type="checkbox" disabled={!canEdit} checked={v} onChange={e => setF({ ...f, [k]: e.target.checked })} /> {label} <small className="cfg-note">{hint}</small></label>
        : SETTING_CHOICES[k] ? <Field key={k} label={label} hint={hint}><Choice label={label} value={String(v)} options={SETTING_CHOICES[k]} onChange={x => setF({ ...f, [k]: x })} /></Field>
        : <Field key={k} label={label} hint={hint}><input aria-label={label} disabled={!canEdit} value={v ?? ''} onChange={e => setF({ ...f, [k]: e.target.value })} /></Field>; })}
    {canEdit ? <><Field label="Reason (kept in the audit log)"><input aria-label="Settings reason" value={reason} onChange={e => setReason(e.target.value)} /></Field>
      <div className="cfg-actions"><button className="primary" disabled={reason.trim().length < 5}>Save</button></div></>
      : <p className="cfg-note">Risk approvers change these settings.</p>}
    <p className="cfg-note">Last changed {when(f.updated_at)} by {f.updated_by}.</p>
    <Msg error={err} notice={msg} />
  </form>;
}

function RuntimeLine({ canRun }: { canRun: boolean }) {
  const [ov, , reload] = useData<Row>('trading/overview', 15_000);
  const [busy, setBusy] = useState(false), [msg, setMsg] = useState('');
  const r = ov?.runtime ?? {};
  return <div className="intel-bar">
    <span className={`cfg-pill ${r.enabled === false ? 'off' : 'ok'}`}>{r.enabled === false ? 'runtime paused' : 'runtime on'}</span>
    <small className="cfg-note">Runs after every feature refresh (about a minute). Last cycle {ago(r.last_run_at)} · {r.deployments ?? 0} deployments · {r.signals ?? 0} signals · {r.orders ?? 0} orders
      {r.duration_ms != null ? ` · ${r.duration_ms} ms` : ''}{r.deployments_with_problems ? ` · ${r.deployments_with_problems} deployments need attention` : ''}</small>
    {canRun && <button disabled={busy} onClick={() => { setBusy(true); void api('trading/runtime/run', 'POST').then(x => { setMsg(`Cycle done: ${x.signals} signals, ${x.orders} orders${x.errors?.length ? `, ${x.errors.length} notes` : ''}.`); reload(); })
      .catch(e => setMsg((e as Error).message)).finally(() => setBusy(false)); }}>{busy ? 'Running…' : 'Run a cycle now'}</button>}
    {msg && <small role="status">{msg}</small>}
  </div>;
}

/* ---------- Stage 4 output: strategy signals and their quality (Stage 3 lives in SignalLibrary.tsx) ---------- */

function SignalTable({ rows, open }: { rows: Row[]; open?: (r: Row) => void }) {
  if (!rows.length) return <p className="cfg-note">No signals yet. They appear when an active deployment's strategy changes its target on a closed bar (Strategies › Runtime shows each deployment's state).</p>;
  return <div className="cfg-scroll"><table className="cfg-table compact intel-table"><thead><tr><th>Bar (UTC)</th><th>Strategy</th><th>Instrument</th><th>Account</th><th>Side</th><th>Strength</th><th>State</th><th>Why</th></tr></thead><tbody>
    {rows.map(r => <tr key={r.id} className={open ? 'clickable' : ''} onClick={() => open?.(r)}>
      <td><small>{utcShort(r.bar_time)}</small></td><td>{r.strategy_code ?? '—'}{r.version_number ? ` v${r.version_number}` : ''} <small className="cfg-note">{r.source === 'MANUAL' ? 'manual' : r.timeframe}</small></td>
      <td>{r.symbol}</td><td>{r.account_code} <small className="cfg-note">{(r.mode ?? 'PAPER').toLowerCase()}</small></td>
      <td><b className={r.side === 'BUY' ? 'up' : r.side === 'SELL' ? 'down' : ''}>{r.side}</b></td><td>{r.strength}</td><td>{statePill(r.state)}</td>
      <td><small>{r.reasons?.length ? r.reasons[0] : (r.explanation ?? [])[0]}</small></td></tr>)}</tbody></table></div>;
}

function SignalBoard({ ctx }: { ctx: Ctx }) {
  const [focus, clear] = useDeploymentFocus('signals');
  const [state, setState] = useState(''), [data, error, reload] = useData<Row>(`trading/signals?limit=500${state ? `&state=${state}` : ''}${focus ? `&deployment_id=${encodeURIComponent(focus.id)}` : ''}`, 20_000);
  const [detail, setDetail] = useState<Row | null>(null), [manual, setManual] = useState<Row | null>(null), [msg, setMsg] = useState(''), [err, setErr] = useState('');
  const { deployments } = Lists();
  const show = (r: Row) => void api(`trading/signals/${r.id}`).then(setDetail).catch(e => setErr((e as Error).message));
  const send = async (e: FormEvent) => {
    e.preventDefault(); if (!manual) return;
    try { const r = await api('trading/signals', 'POST', manual); setManual(null); setMsg(`Manual signal ${r.signal.state.toLowerCase()}${r.signal.reasons?.length ? ': ' + r.signal.reasons.join('; ') : ''}.`); setErr(''); reload(); }
    catch (x) { setErr((x as Error).message); }
  };
  return <section className="intel">
    <div className="intel-bar">
      {focus && <DeploymentFilter label={deployments.find((d: Row) => d.id === focus.id)?.strategy_code ?? 'Selected deployment'} clear={clear} />}
      <select aria-label="Signal state" value={state} onChange={e => setState(e.target.value)}><option value="">All states</option>{['NEW', 'VALID', 'ACTED', 'REJECTED', 'EXPIRED', 'CANCELLED'].map(s => <option key={s}>{s}</option>)}</select>
      {ctx.canOps && <button className="primary" onClick={() => setManual({ deployment_id: focus?.id ?? deployments.find((d: Row) => d.status === 'ACTIVE')?.id ?? '', side: 'BUY', strength: 60, reason: '' })}>Manual signal</button>}
      <button onClick={reload}>Reload</button>
    </div>
    <Msg error={error || err} notice={msg} />
    {data ? <SignalTable rows={data.items ?? []} open={show} /> : !error && <p role="status">Loading strategy signals…</p>}
    {detail && <FloatingWindow storageKey="corei.signal.v1" title={`Signal · ${detail.side} · ${detail.state.toLowerCase()}`} onClose={() => setDetail(null)}
      footer={<div className="cfg-actions">{(detail.state === 'NEW' || detail.state === 'VALID') && (ctx.canOps || ctx.canRisk) && <button onClick={() => {
        const reason = window.prompt('Reason for cancelling this signal'); if (reason) void api(`trading/signals/${detail.id}/cancel`, 'POST', { reason }).then(() => { setDetail(null); reload(); }).catch(e => setErr((e as Error).message)); }}>Cancel signal</button>}
        <button onClick={() => setDetail(null)}>Close</button></div>}>
      <div className="cfg-form">
        <p><b>Why it was raised:</b> {(detail.explanation ?? []).join('; ')}</p>
        {detail.reasons?.length > 0 && <><b>Why it was refused:</b><Reasons list={detail.reasons} /></>}
        {detail.intent && <p><b>Decision:</b> target {detail.intent.target.toLowerCase()} · held {num(detail.intent.current_qty, 2)} → wanted {num(detail.intent.target_qty, 2)} · {statePill(detail.intent.outcome)}
          {detail.intent.order_id && <> · <button className="link" onClick={() => openOrder(detail.intent.order_id)}>see the order →</button></>}</p>}
        <h4>History</h4><table className="cfg-table compact"><tbody>{detail.events.map((e: Row) => <tr key={e.id}><td><small>{when(e.at)}</small></td><td>{statePill(e.state)}</td><td><small>{e.actor}</small></td><td><small>{e.detail}</small></td></tr>)}</tbody></table>
        <h4>Features on the bar</h4><p className="cfg-note">{Object.entries(detail.features ?? {}).map(([k, v]) => `${k} ${num(v, 4)}`).join(' · ') || '—'}</p>
      </div>
    </FloatingWindow>}
    {manual && <FloatingWindow storageKey="corei.signal-manual.v1" title="Manual signal" onClose={() => setManual(null)}
      footer={<div className="cfg-actions"><button className="primary" form="st-manual">Raise signal</button><button onClick={() => setManual(null)}>Cancel</button></div>}>
      <form id="st-manual" className="cfg-form" onSubmit={send}>
        <p className="cfg-note">It goes through the same checks, decision, risk and execution as a strategy's signal.</p>
        <Field label="Deployment"><select aria-label="Signal deployment" required value={manual.deployment_id} onChange={e => setManual({ ...manual, deployment_id: e.target.value })}>
          <option value="">Choose…</option>{deployments.filter((d: Row) => d.status === 'ACTIVE').map((d: Row) => <option key={d.id} value={d.id}>{depName(d)} · {(d.mode ?? 'PAPER').toLowerCase()}</option>)}</select></Field>
        <Field label="Side"><Choice label="Signal side" value={manual.side} options={[['BUY', 'Buy (go long)'], ['SELL', 'Sell (go short)'], ['FLAT', 'Flat (close)']]} onChange={v => setManual({ ...manual, side: v })} /></Field>
        <Field label="Strength (0–100)"><input aria-label="Signal strength" type="number" min={0} max={100} value={manual.strength} onChange={e => setManual({ ...manual, strength: Number(e.target.value) })} /></Field>
        <Field label="Reason"><input aria-label="Signal reason" required minLength={5} value={manual.reason} onChange={e => setManual({ ...manual, reason: e.target.value })} /></Field>
      </form>
    </FloatingWindow>}
  </section>;
}

function Quality() {
  const [data, error] = useData<Row>('trading/signals/quality', 60_000);
  return <section className="intel"><Msg error={error} />
    <p className="cfg-note">Each signal's move over its horizon (10 bars), signed so that + means the market went the signal's way. Hit rate = share of measured signals that were right. Net = the move minus the spread paid at the decision: a strategy can be right more often than not and still lose to cost.</p>
    <table className="cfg-table compact intel-table"><thead><tr><th>Strategy</th><th>Instrument</th><th>Timeframe</th><th>Signals</th><th>Acted</th><th>Refused</th><th>Measured</th><th>Hit rate</th><th>Average move %</th><th title="Spread paid at the decision, % of price">Cost %</th><th title="Average move minus the spread">Net %</th><th title="Share right by more than the spread">Hit after cost</th></tr></thead><tbody>
      {(data?.items ?? []).map((r: Row) => <tr key={r.strategy + r.symbol + r.timeframe}><td>{r.strategy}</td><td>{r.symbol}</td><td>{r.timeframe}</td><td>{r.signals}</td><td>{r.acted}</td><td>{r.rejected}</td>
        <td>{r.measured}</td><td>{r.hit_rate_pct == null ? '–' : `${r.hit_rate_pct}%`}</td><td className={Number(r.avg_return_pct) > 0 ? 'up' : 'down'}>{num(r.avg_return_pct, 3)}</td>
        <td>{num(r.avg_cost_pct, 4)}</td><td className={Number(r.net_return_pct) > 0 ? 'up' : Number(r.net_return_pct) < 0 ? 'down' : ''}>{num(r.net_return_pct, 4)}</td>
        <td>{r.hit_rate_after_cost_pct == null ? '–' : `${r.hit_rate_after_cost_pct}%`}</td></tr>)}
      {data && !(data.items ?? []).length && <tr><td colSpan={12} className="cfg-note">No signals measured yet.</td></tr>}</tbody></table></section>;
}

export function SignalsView() {
  const sections: Section[] = [
    { id: 'overview', label: 'Dashboard', group: 'Overview', hint: 'What the library says now: long, short and flat scores, the strongest scores, the composite of each instrument and the latest flips.', render: () => <SignalDashboard /> },
    { id: 'board', label: 'Live signal board', group: 'Overview', hint: 'Every collected instrument × every library signal with its composite: filter, sort, click a score for its equation with this bar’s numbers.', render: () => <SignalBoardLive /> },
    { id: 'graphs', label: 'Signal graphs', group: 'Work', hint: 'Every signal as nodes and wires (n8n-style) with each node’s value on the bar you choose: inspect, copy, change, check, propose, approve, put to use.', render: ctx => <GraphWorkbench ctx={ctx} purposes={['SIGNAL']} intro="Every library signal is drawn here as a graph and is equal to its code on every bar. Copy one to make your own; once approved it can score a signal definition instead of the library formula." /> },
    { id: 'explain', label: 'Explain an instrument', group: 'Work', hint: 'One instrument: each signal’s formula, its inputs on the last bar, the arithmetic, the side, and a chart against price.', render: ctx => <SignalExplain ctx={ctx} /> },
    { id: 'timeframes', label: 'Across timeframes', group: 'Work', hint: 'One instrument: every signal on every timeframe and the composite of each — do the horizons agree?', render: () => <SignalTimeframes /> },
    { id: 'proof', label: 'Formula proof', group: 'Work', hint: 'The home of research proof: 1 pick an instrument, timeframes and formulas; 2 run (progress shown); 3 the result grouped by what to do (approve, in use, close, the rest), each opening its card. Every run and cell stays under "advanced".', render: ctx => <FormulaProof ctx={ctx} /> },
    { id: 'research', label: 'Signal research', group: 'Work', hint: 'Does one signal predict? Information coefficient, t-stat, hit rate, quintiles, turnover and cost over several horizons.', render: () => <SignalResearch /> },
    { id: 'rank', label: 'Rank every signal', group: 'Work', hint: 'Every active signal researched on the same bars and ranked: the candidates for a strategy’s signal blend.', render: ctx => <ResearchAll ctx={ctx} /> },
    { id: 'correlation', label: 'Signal correlation', group: 'Monitor', hint: 'How alike the signals are on one instrument: redundant pairs count twice in a blend.', render: () => <SignalCorrelation /> },
    { id: 'flips', label: 'Signal flips', group: 'Monitor', hint: 'Every time a signal changed side on a closed bar.', render: () => <SignalFlips /> },
    { id: 'proof-settings', label: 'Proof settings', group: 'Configure', hint: 'How formulas are proven and traded: barriers, costs, validation bars, history, the Brain and the plan (the same settings as Signal cockpit › Research settings).', render: ctx => <ProofSettings ctx={ctx} /> },
    { id: 'library', label: 'Signal library', group: 'Configure', hint: 'Every signal formula with its parameters, threshold and timeframes: tune, pause or add your own.', render: ctx => <SignalLibrary ctx={ctx} /> },
    { id: 'formulas', label: 'Calculations & formulas', group: 'Configure', hint: 'Every signal formula, the side rule, the composite, flips, correlation and how research measures prediction.', render: () => <Formulas stage="Signals" /> },
  ];
  return <StageShell view="Signals" sections={sections} />;
}

/* ---------- Stage 4 · Strategies ---------- */

function Runtime({ ctx }: { ctx: Ctx }) {
  const [focus, clear] = useDeploymentFocus('runtime');
  const [data, error] = useData<Row>('trading/runtime', 15_000);
  const deployment = data?.items?.find((r: Row) => r.deployment_id === focus?.id);
  return <section className="intel">
    {focus && <DeploymentFilter label={deployment?.strategy_code ?? 'Selected deployment'} clear={clear} />}
    <RuntimeLine canRun={ctx.canOps || ctx.canRisk} />
    <RunsLine />
    <div className="intel-bar"><button onClick={() => goto('Strategies', 'registry')}>Strategies & evidence</button><button onClick={() => goto('Strategies', 'deployments')}>Deployments</button></div>
    <Msg error={error} />
    <div className="cfg-scroll"><table className="cfg-table compact intel-table"><thead><tr><th>Strategy</th><th>Algorithm</th><th>Instrument</th><th>Account</th><th>Mode</th><th>Timeframe</th><th>Data from</th><th>Last bar</th><th>Target</th><th>State</th></tr></thead><tbody>
      {(data?.items ?? []).filter((r: Row) => !focus || r.deployment_id === focus.id).map((r: Row) => <tr key={r.deployment_id}><td>{r.strategy_code} v{r.version_number}</td><td><small>{r.algorithm}</small></td><td>{r.symbol}</td><td>{r.account_code}</td>
        <td>{(r.mode ?? 'PAPER').toLowerCase()}</td><td>{r.timeframe}</td><td><small>{r.source_symbol ?? '—'}</small></td><td><small>{r.last_bar_time ? utcShort(r.last_bar_time) : '—'}</small></td>
        <td>{r.last_target ?? '—'}</td><td>{r.status !== 'ACTIVE' ? pill(r.status, 'off') : r.last_error ? <small className="cfg-error-text">{r.last_error}</small> : pill('running', 'ok')}</td></tr>)}
      {data && !(data.items ?? []).some((r: Row) => !focus || r.deployment_id === focus.id) && <tr><td colSpan={10} className="cfg-note">
        {focus ? 'The linked deployment or its runtime evidence is unavailable.' : 'No deployment has run yet. Approve a version in Setup, then configure and activate a deployment.'}
      </td></tr>}
    </tbody></table></div>
    <p className="cfg-note">Each active deployment is evaluated once per newly closed bar of its timeframe, from its data source's bars and the same features as Market intelligence. The first bar after activation is only recorded; signals start from the next one.</p>
  </section>;
}

function ParamInputs({ schema, value, change }: { schema: Row; value: Row; change: (v: Row) => void }) {
  const all: Row = schema?.properties ?? {}, blend = 'components' in all;
  const props: Row = blend ? Object.fromEntries(Object.entries(all).filter(([k]) => !['components', 'entry', 'exit', 'gates'].includes(k))) : all;   // BlendEditor edits these
  return <><div className="st-params">{Object.entries(props).map(([k, p]: [string, any]) => {
    const enumOf = p.enum ?? p.anyOf?.find((x: Row) => x.enum)?.enum ?? (p.$ref ? undefined : undefined);
    const choices: string[] | undefined = p.type === 'array' ? p.items?.enum ?? p.items?.anyOf?.find((x: Row) => x.enum)?.enum : undefined;
    if (choices) return <Field key={k} label={k.replace(/_/g, ' ')} hint={p.description}><span className="st-choices">{choices.map(c => {
      const on: string[] = value[k] ?? [];   // e.g. allowed_regimes: tick the market states this strategy may enter in (none = any)
      return <label key={c}><input type="checkbox" aria-label={`${k} ${c}`} checked={on.includes(c)}
        onChange={e => change({ ...value, [k]: e.target.checked ? [...on, c] : on.filter(x => x !== c) })} /> {c.toLowerCase().replace(/_/g, ' ')}</label>; })}</span></Field>;
    if (p.type === 'array') return <Field key={k} label={k.replace(/_/g, ' ')} hint="Conditions as JSON: [{&quot;field&quot;:&quot;rsi14&quot;,&quot;op&quot;:&quot;<&quot;,&quot;value&quot;:&quot;30&quot;}]">
      <textarea aria-label={`Parameter ${k}`} rows={2} value={JSON.stringify(value[k] ?? [])} onChange={e => { try { change({ ...value, [k]: JSON.parse(e.target.value) }); } catch { /* keep typing */ } }} /></Field>;
    const opts = enumOf ?? (k === 'timeframe' ? ['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'] : k === 'direction' ? ['BOTH', 'LONG_ONLY', 'SHORT_ONLY'] : null);
    return <Field key={k} label={k.replace(/_/g, ' ')} hint={p.description}>{opts ? <select aria-label={`Parameter ${k}`} value={value[k] ?? p.default ?? opts[0]} onChange={e => change({ ...value, [k]: e.target.value })}>
      {opts.map((o: string) => <option key={o}>{o}</option>)}</select>
      : <input aria-label={`Parameter ${k}`} inputMode="decimal" value={value[k] ?? p.default ?? ''} onChange={e => change({ ...value, [k]: e.target.value === '' ? undefined : Number(e.target.value) })} />}</Field>;
  })}</div>{blend && <BlendEditor value={value} change={change} />}</>;
}

function Sparkline({ points }: { points: { t: string; equity: string }[] }) {
  if (points.length < 2) return null;
  const ys = points.map(p => Number(p.equity)), lo = Math.min(...ys), hi = Math.max(...ys), W = 700, H = 120;
  const x = (i: number) => (i / (points.length - 1)) * W, y = (v: number) => H - ((v - lo) / ((hi - lo) || 1)) * (H - 10) - 5;
  return <svg className="st-spark" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Equity curve"><polyline fill="none" stroke="var(--ready)" strokeWidth="1.5" points={points.map((p, i) => `${x(i)},${y(Number(p.equity))}`).join(' ')} /></svg>;
}

function Backtest({ ctx }: { ctx: Ctx }) {
  const [algos] = useData<Row>('trading/algorithms', 0), [sources] = useData<Row>('trading/sources', 0), [runs, , reloadRuns] = useData<Row>('trading/backtests', 0);
  const { strategies } = Lists();
  const [versions, setVersions] = useState<Row[]>([]), [strategyId, setStrategyId] = useState('');
  const today = new Date(), monthAgo = new Date(Date.now() - 30 * 86400_000);
  const [f, setF] = useState<Row>({ use: 'VERSION', strategy_version_id: '', algorithm: 'EMA_CROSSOVER', parameters: { timeframe: 'H1', fast: 9, slow: 21 }, source: '',
    range_from: monthAgo.toISOString().slice(0, 10), range_to: today.toISOString().slice(0, 10), quantity: '1', spread_ticks: 0, commission_per_lot: '0', starting_capital: '100000', cost_model: 'FLAT',
    fill_model: 'NEXT_OPEN', latency_bars: 0, slippage_model: 'NONE', slippage_bps: '0', max_participation_pct: '' });
  const [compare, setCompare] = useState<string[]>([]), [compared, setCompared] = useState<Row[] | null>(null);
  const [result, setResult] = useState<Row | null>(null), [err, setErr] = useState(''), [busy, setBusy] = useState(false);
  const evidence = useScanEvidence('backtest');
  const code = useRecordField('Strategies', 'backtest', 'strategy');
  const version = useRecordField('Strategies', 'backtest', 'strategy_version');
  const runId = useRecordField('Strategies', 'backtest', 'run');
  const [linkedRun, linkedRunError] = useData<Row>(runId ? 'trading/backtests/' + runId : null, 0);
  const wrongRun = linkedRun && version && linkedRun.strategy_version_id !== version;
  useEffect(() => { setResult(wrongRun ? null : linkedRun); }, [linkedRun, wrongRun, version, runId]);
  const evidenceStrategyId = strategies.find((row: Row) => row.code === code)?.id;
  useEffect(() => {
    if (!evidenceStrategyId || !version) return;
    setStrategyId(String(evidenceStrategyId));
    setF(value => ({ ...value, use: 'VERSION', strategy_version_id: version,
      source: evidence ? evidence.account_id + '|' + evidence.broker_symbol : '' }));
  }, [evidence, evidenceStrategyId, version]);
  useEffect(() => {
    let live = true;
    setVersions([]);
    if (strategyId) void api(`config/strategies/${strategyId}/versions`)
      .then(data => { if (live) setVersions(data.items); }).catch(() => undefined);
    return () => { live = false; };
  }, [strategyId]);
  const sourceOptions = sources?.items ?? [];
  const evidenceSource = evidence && evidence.account_id + '|' + evidence.broker_symbol;
  const algo = (algos?.items ?? []).find((a: Row) => a.id === f.algorithm);
  const run = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setErr('');
    const source = String(f.source), separator = source.indexOf('|');
    const account_id = source.slice(0, separator), broker_symbol = source.slice(separator + 1);
    try {
      const body: Row = { account_id, broker_symbol, range_from: new Date(f.range_from).toISOString(), range_to: new Date(f.range_to + 'T23:59:59Z').toISOString(),
        quantity: String(f.quantity), spread_ticks: Number(f.spread_ticks), commission_per_lot: String(f.commission_per_lot), starting_capital: String(f.starting_capital), cost_model: f.cost_model,
        fill_model: f.fill_model, latency_bars: Number(f.latency_bars), slippage_model: f.slippage_model, slippage_bps: String(f.slippage_bps || '0'),
        ...(f.max_participation_pct ? { max_participation_pct: String(f.max_participation_pct) } : {}) };
      if (f.use === 'VERSION') body.strategy_version_id = f.strategy_version_id; else { body.algorithm = f.algorithm; body.parameters = f.parameters; }
      setResult(await api('trading/backtests', 'POST', body)); reloadRuns();
    } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  };
  const m = result?.metrics;
  return <section className="intel">
    <form className="cfg-form" onSubmit={run}>
      {evidence && <p className="cfg-note">Scan selection · {evidence.instrument_symbol} · {evidence.strategy_code} · {evidence.timeframe} · {evidence.broker_symbol}{evidence.bar_time ? ` · evaluated ${evidence.bar_time} (UTC)` : ''}. Review the date range and costs before running.</p>}
      <Field label="Rules to test"><Choice label="Backtest rules" value={f.use} options={[['VERSION', 'A strategy version'], ['IDEA', 'An algorithm and parameters (idea)']]} onChange={v => setF({ ...f, use: v })} /></Field>
      {f.use === 'VERSION' ? <div className="cfg-pair">
        <Field label="Strategy"><select aria-label="Backtest strategy" value={strategyId} onChange={e => { setStrategyId(e.target.value); setF({ ...f, strategy_version_id: '' }); }}><option value="">Choose…</option>{strategies.map((s: Row) => <option key={s.id} value={s.id}>{s.code}</option>)}</select></Field>
        <Field label="Version"><select aria-label="Backtest version" required value={f.strategy_version_id} onChange={e => setF({ ...f, strategy_version_id: e.target.value })}><option value="">Choose…</option>
          {versions.map(v => <option key={v.id} value={v.id}>v{v.number} · {v.state.toLowerCase()} · {v.algorithm}</option>)}</select></Field></div>
        : <><Field label="Algorithm" hint={algo?.description}><select aria-label="Backtest algorithm" value={f.algorithm} onChange={e => setF({ ...f, algorithm: e.target.value, parameters: { timeframe: f.parameters.timeframe } })}>
            {(algos?.items ?? []).map((a: Row) => <option key={a.id} value={a.id}>{a.label}</option>)}</select></Field>
          {algo && <ParamInputs schema={algo.schema} value={f.parameters} change={p => setF({ ...f, parameters: p })} />}</>}
      <Field label="Data (collected source)"><select aria-label="Backtest source" required value={f.source} onChange={e => setF({ ...f, source: e.target.value })}><option value="">Choose…</option>
        {evidence && evidenceSource && !sourceOptions.some((s: Row) => s.account_id + '|' + s.broker_symbol === evidenceSource) &&
          <option value={evidenceSource}>{evidence.broker_symbol} · Scan source</option>}
        {sourceOptions.map((s: Row) => <option key={s.account_id + s.broker_symbol} value={`${s.account_id}|${s.broker_symbol}`}>{s.account_code} · {s.broker_symbol}{s.first_bar ? ` · bars ${s.first_bar.slice(0, 10)} → ${String(s.last_bar).slice(0, 10)}` : ' · no bars yet'}</option>)}</select></Field>
      <div className="cfg-pair"><Field label="From"><input aria-label="Backtest from" type="date" value={f.range_from} onChange={e => setF({ ...f, range_from: e.target.value })} /></Field>
        <Field label="To"><input aria-label="Backtest to" type="date" value={f.range_to} onChange={e => setF({ ...f, range_to: e.target.value })} /></Field></div>
      <div className="cfg-pair"><Field label="Quantity (lots)"><input aria-label="Backtest quantity" value={f.quantity} onChange={e => setF({ ...f, quantity: e.target.value })} /></Field>
        <Field label="Spread paid on buys (ticks)" hint="Bars are bid prices"><input aria-label="Backtest spread" type="number" min={0} value={f.spread_ticks} onChange={e => setF({ ...f, spread_ticks: e.target.value })} /></Field></div>
      <Field label="Costs" hint="Schedule: the fee schedule in force on each fill's day (Setup › Reference data), Indian option charges and overnight swap">
        <Choice label="Backtest cost model" value={f.cost_model} options={[['FLAT', 'Flat commission per lot'], ['SCHEDULE', 'Fee schedule in force (cost engine)']]} onChange={v => setF({ ...f, cost_model: v })} /></Field>
      <div className="cfg-pair">{f.cost_model === 'FLAT' && <Field label="Commission per lot"><input aria-label="Backtest commission" value={f.commission_per_lot} onChange={e => setF({ ...f, commission_per_lot: e.target.value })} /></Field>}
        <Field label="Starting capital"><input aria-label="Backtest capital" value={f.starting_capital} onChange={e => setF({ ...f, starting_capital: e.target.value })} /></Field></div>
      <details className="cfg-advanced"><summary>Fill realism</summary>
        <div className="cfg-pair"><Field label="Spread" hint="Recorded: the spread the collector stored on each bar (the fixed ticks above where a bar has none)">
          <Choice label="Backtest fill model" value={f.fill_model} options={[['NEXT_OPEN', 'Fixed ticks (above)'], ['RECORDED_SPREAD', 'Recorded on each bar']]} onChange={v => setF({ ...f, fill_model: v })} /></Field>
          <Field label="Latency (bars)" hint="A decision reaches the market this many bars later"><input aria-label="Backtest latency" type="number" min={0} max={50} value={f.latency_bars} onChange={e => setF({ ...f, latency_bars: e.target.value })} /></Field></div>
        <div className="cfg-pair"><Field label="Slippage" hint="From our fills: the median slippage of our own broker fills on this instrument (last 180 days)">
          <Choice label="Backtest slippage" value={f.slippage_model} options={[['NONE', 'None'], ['BPS', 'Fixed (basis points)'], ['TCA', 'From our fills']]} onChange={v => setF({ ...f, slippage_model: v })} /></Field>
          {f.slippage_model === 'BPS' && <Field label="Slippage (bps)"><input aria-label="Backtest slippage bps" value={f.slippage_bps} onChange={e => setF({ ...f, slippage_bps: e.target.value })} /></Field>}
          <Field label="Volume cap (%)" hint="An entry takes at most this share of the bar's volume (exchanges; MT5 FX volume is a tick count). Empty = no cap">
            <input aria-label="Backtest participation" value={f.max_participation_pct} onChange={e => setF({ ...f, max_participation_pct: e.target.value })} /></Field></div>
      </details>
      {(ctx.canOps || ctx.canRisk) && <div className="cfg-actions"><button className="primary" disabled={busy}>{busy ? 'Running…' : 'Run backtest'}</button></div>}
      <p className="cfg-note">Point in time: a decision on a bar's close is filled at the next bar's open. Same code as the live runtime.</p>
    </form>
    <Msg error={err || linkedRunError || (wrongRun ? 'This run belongs to a different strategy version.' : '')} />
    {code && version && <button onClick={() => openWorkflow(code, version)}>Return to version workflow</button>}
    {m && <>
      <Kpis items={[['Net P&L', money(m.net_pnl, m.currency), undefined, Number(m.net_pnl) >= 0 ? 'up' : 'down'], ['Return', `${m.return_pct}%`], ['Trades', m.trades], ['Win rate', m.win_rate_pct == null ? '–' : `${m.win_rate_pct}%`],
        ['Profit factor', m.profit_factor ?? '–'], ['Largest drawdown', `${m.max_drawdown_pct}%`], ['Sharpe', m.sharpe ?? '–'], ['Time in market', `${m.exposure_pct}%`]]} />
      <Sparkline points={result!.equity} />
      {m.note && <p className="cfg-note">{m.note}</p>}
      {m.overfit && <p className="cfg-note" aria-label="Overfitting">
        Confidence the true Sharpe is above zero: <b>{m.overfit.psr == null ? '–' : `${Math.round(m.overfit.psr * 100)}%`}</b> · after {m.overfit.trials} tries on this data
        (deflated): <b>{m.overfit.dsr == null ? '–' : `${Math.round(m.overfit.dsr * 100)}%`}</b>
        {result!.registry && <> · data <code>{String(result!.registry.data_hash).slice(0, 12)}</code> · release {result!.registry.release}</>}
        {m.fill_model && <> · fills: {m.fill_model === 'RECORDED_SPREAD' ? 'recorded spread' : 'fixed spread'}{m.latency_bars ? `, ${m.latency_bars} bar(s) late` : ''}{m.slippage_model !== 'NONE' ? `, slippage ${m.slippage_bps} bps (${m.slippage_model === 'TCA' ? 'our fills' : 'fixed'})` : ''}{m.partial_entries ? `, ${m.partial_entries} partial entries` : ''}</>}
      </p>}
      <h4>Trades ({result!.trades.length})</h4>
      <div className="cfg-scroll st-short"><table className="cfg-table compact intel-table"><thead><tr><th>Side</th><th>Entry</th><th>Price</th><th>Exit</th><th>Price</th><th>P&L</th><th>Exit reason</th></tr></thead><tbody>
        {result!.trades.slice().reverse().map((t: Row, i: number) => <tr key={i}><td>{t.side}</td><td><small>{t.entry_time.slice(0, 16).replace('T', ' ')}</small></td><td>{t.entry}</td>
          <td><small>{t.exit_time.slice(0, 16).replace('T', ' ')}</small></td><td>{t.exit}</td><td className={Number(t.pnl) >= 0 ? 'up' : 'down'}>{t.pnl}</td><td><small>{t.reason}</small></td></tr>)}</tbody></table></div></>}
    <h4>Earlier runs</h4>
    <div className="cfg-actions"><button disabled={compare.length < 2} onClick={() => void api(`trading/backtests/compare?ids=${compare.join(',')}`).then(d => setCompared(d.items)).catch(x => setErr((x as Error).message))}>
      Compare selected ({compare.length})</button></div>
    <table className="cfg-table compact intel-table"><thead><tr><th aria-label="Select" /><th>When</th><th>Rules</th><th>Data</th><th>Timeframe</th><th>Period</th><th>Trades</th><th>Net P&L</th><th>Drawdown</th><th>Deflated Sharpe</th></tr></thead><tbody>
      {(runs?.items ?? []).map((r: Row) => <tr key={r.id} className="clickable" onClick={() => void api(`trading/backtests/${r.id}`).then(setResult)}>
        <td onClick={e => e.stopPropagation()}><input type="checkbox" aria-label={`Compare ${r.id}`} checked={compare.includes(r.id)}
          onChange={e => setCompare(e.target.checked ? [...compare, r.id].slice(-6) : compare.filter(x => x !== r.id))} /></td><td><small>{when(r.created_at)}</small></td>
        <td>{r.strategy_code ? `${r.strategy_code} v${r.version_number}` : r.algorithm}</td><td>{r.account_code} · {r.broker_symbol}</td><td>{r.timeframe}</td>
        <td><small>{r.range_from.slice(0, 10)} → {r.range_to.slice(0, 10)}</small></td><td>{r.metrics.trades}</td><td>{r.metrics.net_pnl}</td><td>{r.metrics.max_drawdown_pct}%</td>
        <td>{r.metrics.overfit?.dsr == null ? '–' : `${Math.round(r.metrics.overfit.dsr * 100)}%`}</td></tr>)}</tbody></table>
    {compared && <><h4>Side by side</h4>
      <table className="cfg-table compact intel-table" aria-label="Backtest comparison"><thead><tr><th /> {compared.map((c, i) => <th key={c.id}>Run {i + 1}</th>)}</tr></thead><tbody>
        {([['Rules', (c: Row) => `${c.algorithm} ${JSON.stringify(c.parameters)}`], ['Data', (c: Row) => `${c.broker_symbol} ${c.timeframe} · ${String(c.data_hash ?? '').slice(0, 12)}`],
          ['Fills', (c: Row) => `${c.metrics.fill_model ?? 'NEXT_OPEN'}${c.metrics.latency_bars ? ` +${c.metrics.latency_bars} bars` : ''} · slippage ${c.metrics.slippage_bps ?? 0} bps`],
          ['Net P&L', (c: Row) => c.metrics.net_pnl], ['Trades', (c: Row) => c.metrics.trades], ['Mean trade (95% range)', (c: Row) => c.trade_ci.mean == null ? '–' : `${c.trade_ci.mean} (${c.trade_ci.low ?? '–'} … ${c.trade_ci.high ?? '–'})`],
          ['Sharpe', (c: Row) => c.metrics.sharpe ?? '–'], ['Above zero (PSR)', (c: Row) => c.metrics.overfit?.psr == null ? '–' : `${Math.round(c.metrics.overfit.psr * 100)}%`],
          ['After tries (DSR)', (c: Row) => c.metrics.overfit?.dsr == null ? '–' : `${Math.round(c.metrics.overfit.dsr * 100)}% of ${c.metrics.overfit.trials}`],
          ['Drawdown', (c: Row) => `${c.metrics.max_drawdown_pct}%`]] as [string, (c: Row) => any][]).map(([label, get]) =>
          <tr key={label}><th>{label}</th>{compared.map(c => <td key={c.id}>{get(c)}</td>)}</tr>)}</tbody></table>
      <p className="cfg-note">A mean-trade range that includes zero, or a deflated Sharpe well under 95%, means the result could be luck. Same data fingerprint = same bars.</p></>}
  </section>;
}

function Performance() {
  const [data, error] = useData<Row>('trading/performance', 30_000);
  const [account, setAccount] = useState(''), [ret, setRet] = useState<Row | null>(null), [retErr, setRetErr] = useState('');
  const accounts: [string, string][] = [...new Map((data?.items ?? []).map((r: Row) => [r.account_id, r.account_code])).entries()] as [string, string][];
  const showReturns = (id: string) => { setAccount(id); setRet(null); setRetErr(''); if (id) void api(`trading/performance/returns/${id}?days=365`).then(setRet).catch(e => setRetErr((e as Error).message)); };
  return <section className="intel"><Msg error={error || retErr} />
    <table className="cfg-table compact intel-table"><thead><tr><th>Strategy</th><th>Mode</th><th>Instrument</th><th>Account</th><th>Fills</th><th>Realised</th><th>Commission</th><th>Broker charges</th><th>Swap</th><th>Net</th><th>Slippage</th><th>Open</th><th>Unrealised</th><th>Win rate</th><th>Profit factor</th></tr></thead><tbody>
      {(data?.items ?? []).map((r: Row, i: number) => <tr key={i}><td>{r.strategy}{r.version ? ` v${r.version}` : ''}</td><td>{(r.mode ?? '—').toLowerCase()}</td><td>{r.symbol}</td><td>{r.account_code}</td><td>{r.fills}</td>
        <td className={Number(r.realised) >= 0 ? 'up' : 'down'}>{money(r.realised, r.currency)}</td><td>{money(r.commission ?? 0, r.currency)}</td>
        <td>{money(r.broker_costs ?? 0, r.costs_currency ?? r.currency)}</td><td>{money(r.swap ?? 0, r.costs_currency ?? r.currency)}</td>
        <td className={r.net == null ? '' : Number(r.net) >= 0 ? 'up' : 'down'}>{r.net == null ? <small className="cfg-note">{r.net_note ?? '–'}</small> : money(r.net, r.currency)}</td>
        <td>{money(r.slippage_cost ?? 0, r.currency)}</td><td>{num(r.open_qty, 2)}</td><td className={Number(r.unrealised) >= 0 ? 'up' : 'down'}>{money(r.unrealised, r.currency)}</td>
        <td>{r.win_rate_pct == null ? '–' : `${r.win_rate_pct}%`}</td><td>{r.profit_factor ?? '–'}</td></tr>)}
      {data && !(data.items ?? []).length && <tr><td colSpan={15} className="cfg-note">No fills yet.</td></tr>}</tbody></table>
    <p className="cfg-note">P&L in the instrument's quote currency (EURUSD in USD, NIFTY in INR); broker charges and swap as the broker reports them, in the account's currency.
      Net = realised − commission − broker charges + swap. Slippage (against the arrival price) is already inside realised and shown for reference. Win rate and profit factor count closing fills.</p>
    <h4>Time-weighted return</h4>
    <div className="intel-bar"><select aria-label="Return account" value={account} onChange={e => showReturns(e.target.value)}><option value="">Choose an account…</option>
      {accounts.map(([id, code]) => <option key={id} value={id}>{code}</option>)}</select></div>
    {ret && <p className="cfg-note">Last 365 days: <b>{(Number(ret.twr) * 100).toFixed(2)}%</b> over {ret.periods.length} periods · deposits and withdrawals {num(ret.flows, 2)} (not counted as return){ret.skipped_periods ? ` · ${ret.skipped_periods} periods with no capital skipped` : ''}</p>}
  </section>;
}

export function StrategiesView() {
  const sections: Section[] = [
    { id: 'registry', label: 'Strategies & evidence', group: 'Overview', hint: 'Create, version and review strategies. Open an approved version to start a deployment.', render: ctx => <StrategyRegistry roles={ctx.user.roles ?? []} /> },
    { id: 'deployments', label: 'Deployments', group: 'Monitor', hint: 'Configure Paper and broker deployments with their instrument, account and feed.', render: ctx => <StrategyDeployments roles={ctx.user.roles ?? []} /> },
    { id: 'overview', label: 'Dashboard', group: 'Monitor', hint: 'Every strategy at once: position and P&L, last signal and decision, drift, and how its decisions reach execution — pause, resume, change handoff.', render: ctx => <StrategyDashboard ctx={ctx} /> },
    { id: 'runtime', label: 'Runtime', group: 'Monitor', hint: 'Every deployment: is it running, on which bar, what target, and what needs attention.', render: ctx => <Runtime ctx={ctx} /> },
    { id: 'library', label: 'Strategy library', group: 'Overview', hint: 'Every strategy formula (100 and growing): search, read its equation and range, try it on an instrument, add it as a signal or create a draft strategy.', render: ctx => <StrategyLibrary ctx={ctx} /> },
    { id: 'signals', label: 'Strategy signals', group: 'Monitor', hint: 'Signals raised by running strategies (and by hand) with their state and reasons; open one for its history; raise one by hand.', render: ctx => <SignalBoard ctx={ctx} /> },
    { id: 'intents', label: 'Trade decisions', group: 'Monitor', hint: 'What each signal decided: target, position held, the order needed, and how it went to execution.', render: ctx => <DecisionFlow ctx={ctx} compact /> },
    { id: 'backtest', label: 'Backtest', group: 'Work', hint: 'A version, or an idea, on stored history with costs; trades, equity and metrics.', render: ctx => <Backtest ctx={ctx} /> },
    { id: 'research', label: 'Research campaigns', group: 'Work', hint: 'Batch backtests, cost scenarios, holdouts and portfolio comparisons.', render: ctx => <ResearchCampaigns ctx={ctx} /> },
    { id: 'compare', label: 'Compare backtests', group: 'Work', hint: 'Up to six saved backtests side by side: every metric and the equity curves.', render: () => <BacktestCompare /> },
    { id: 'validation', label: 'Validation', group: 'Work', hint: 'Does an intelligence predict, on data it never saw? Shadow → advisory → gating, only on evidence.', render: ctx => <Validation ctx={ctx} /> },
    { id: 'optimise', label: 'Optimise', group: 'Work', hint: 'Every combination of parameter values, and walk-forward: chosen on one part, tested on the next.', render: ctx => <Optimise ctx={ctx} /> },
    { id: 'performance', label: 'Performance', group: 'Monitor', hint: 'Live results per strategy, instrument and account (paper and real).', render: () => <Performance /> },
    { id: 'quality', label: 'Signal quality', group: 'Monitor', hint: 'Were the strategies\' signals right? Forward move and hit rate per strategy and instrument.', render: () => <Quality /> },
    { id: 'drift', label: 'Drift', group: 'Monitor', hint: 'Is each running strategy still behaving like its backtest?', render: ctx => <Drift ctx={ctx} /> },
    { id: 'checks', label: 'Checks and decision', group: 'Configure', hint: 'The checks every strategy signal passes, and how signals become a decision.',
      render: ctx => <SettingsForm canEdit={ctx.canRisk} fields={['max_quote_age_seconds', 'max_spread_atr_pct', 'block_on_event', 'min_strength', 'decision_mode', 'agree_count']} /> },
    { id: 'drift-settings', label: 'Drift settings', group: 'Configure', hint: 'When live results count as drift.', render: ctx => <SettingsForm canEdit={ctx.canRisk} fields={['drift_min_trades', 'drift_tolerance_pct', 'drift_action', 'drift_cusum_k', 'drift_cusum_h']} /> },
    { id: 'algorithms', label: 'Strategy rules', group: 'Configure', hint: 'The rule sets a version can use, each with its equation, strength formula and parameters.', render: () => <AlgorithmEquations /> },
    { id: 'formulas', label: 'Calculations & formulas', group: 'Configure', hint: 'Every algorithm’s rule, sizing (fixed, value, % of equity at an ATR stop), protective exits, backtest fills and metrics, walk-forward and drift.', render: () => <Formulas stage="Strategies" /> },
    { id: 'graphs', label: 'Calculation graphs', group: 'Configure', hint: 'Strategy rules, sizing and stop/target as graphs (n8n-style): draft, check on stored bars, propose and approve; an approved rule graph runs as a strategy (Strategies › Strategies & evidence › algorithm Calculation graph).', render: ctx => <GraphWorkbench ctx={ctx} purposes={['STRATEGY_RULE', 'SIZING', 'PROTECTIVE']} /> },
    // 1.32.0 (DEC-181): this page is the book of strategies; one strategy's work (case, gates, robustness, regime, capacity, research log,
    // options, health, why, challenger) lives in the Strategy Studio, and those old addresses redirect there (nav.STUDIO_REDIRECTS).
    { id: 'si-cockpit', label: 'Strategy book', group: 'Overview', hint: 'Every strategy\'s stage, gates, health, decay and next step at once (Simple or Pro columns); open one in the Studio.', render: ctx => <StrategyCockpit ctx={ctx} /> },
    { id: 'si-leaderboard', label: 'Leaderboard', group: 'Work', hint: 'Strategies ranked on evidence with admission tests.', render: () => <StrategyLeaderboard /> },
    { id: 'si-portfolio', label: 'Strategy portfolio', group: 'Monitor', hint: 'Strategies as a book: correlation, diversification and allocation proposals.', render: ctx => <StrategyPortfolio ctx={ctx} /> },
    { id: 'si-settings', label: 'Strategy intelligence settings', group: 'Configure', hint: 'Mode (retail / professional / institutional), gate thresholds, decay, regime check, allocation, assistant.', render: ctx => <StrategyIntelSettings ctx={ctx} /> },
    { id: 'runtime-settings', label: 'Runtime switch', group: 'Configure', hint: 'Pause or resume every strategy at once.',
      render: ctx => <SettingsForm canEdit={ctx.canRisk} fields={['runtime_enabled']} intro="Paused: no deployment is evaluated and no new signal is raised; orders already working stay as they are. Pause one deployment from Strategies › Deployments." /> },
  ];
  useEffect(() => {   // an old address (Strategies › Strategy workflow, › Strategy case …) opens the Studio stage that holds it now
    const q = new URLSearchParams(window.location.search), section = q.get('section') ?? '';
    if (q.get('view') !== 'Strategies' || !STUDIO_REDIRECTS[section]) return;
    if (section === 'workflow' && (q.get('strategy_version') || q.get('strategy'))) openWorkflow(q.get('strategy') ?? '', q.get('strategy_version') ?? undefined);
    else goto('Strategies', section);
  }, []);
  return <StageShell view="Strategies" sections={sections} groupLabels={{ Overview: 'Book', Work: 'Research tools', Monitor: 'Run & allocate', Configure: 'Settings' }} defaultSection="si-cockpit" initialTabs={['si-cockpit', 'registry', 'library', 'research', 'deployments']} />;
}

/* ---------- Stage 5 · Risk ---------- */

const SCOPES: [string, string][] = [['FIRM', 'Firm (everything)'], ['ACCOUNT', 'Account'], ['STRATEGY', 'Strategy'], ['INSTRUMENT', 'Instrument'], ['DEPLOYMENT', 'Deployment']];
// 1.28.0: limits also per desk, broker and user (kill switches keep their scopes; trading states cover all eight).
const LIMIT_SCOPES: [string, string][] = [...SCOPES, ['DESK', 'Desk'], ['BROKER', 'Broker'], ['USER', 'User']];


function RiskOverview({ ctx }: { ctx: Ctx }) {
  const [ov, overviewError] = useData<Row>('trading/overview', 15_000);
  const [exp, exposureError] = useData<Row>('trading/risk/exposure', 20_000);
  const [kills, switchError] = useData<Row>('trading/risk/kill-switches', 15_000);
  const [lims] = useData<Row>('trading/risk/limits', 30_000);
  const l = Lists(), [q, setQ] = useState(''), [gaps, setGaps] = useState(false);
  // Coverage (0.69.2): every account, not only those with exposure, so an account with no limits is visible.
  const expo = new Map((exp?.accounts ?? []).map((a: Row) => [a.account_id, a]));
  const limitsOf = (id: string) => (lims?.items ?? []).filter((x: Row) => x.scope === 'ACCOUNT' && x.target_id === id && x.enabled !== false).length;
  const firmKill = (kills?.items ?? []).some((k: Row) => k.scope === 'FIRM');
  const killed = (id: string) => firmKill || (kills?.items ?? []).some((k: Row) => k.scope === 'ACCOUNT' && k.target_id === id);
  const cover = targetsOf('ACCOUNT', l).filter(([id, n, g]) => (!q || `${n} ${g}`.toLowerCase().includes(q.toLowerCase())) && (!gaps || !limitsOf(id)));
  return <section className="intel">
    <div className="intel-bar" aria-label="Risk workflow">
      <button onClick={() => ctx.open('limits')}>Review limits</button>
      <button onClick={() => ctx.open('kill')}>Review kill switches</button>
      <button onClick={() => ctx.open('decisions')}>Investigate risk checks</button>
      <button onClick={() => ctx.open('stress')}>Run a stress test</button>
    </div>
    <Msg error={[overviewError, exposureError, switchError].filter(Boolean).join(' · ')} />
    {!ov && !overviewError && <p role="status">Loading risk summary…</p>}
    {ov && <Kpis items={[['Kill switches on', ov.kill_switches, 'New orders stopped for these scopes', ov.kill_switches ? 'warn' : ''],
      ['Enabled limits', ov.limits, 'Across all scopes'], ['Refused today (UTC)', ov.refused_today],
      ['Open positions', ov.positions], ['Working orders', ov.open_orders]]} />}
    {ov?.limits === 0 && !overviewError && <p className="cfg-error">No risk limits are enabled. Other pre-trade checks still apply. <button onClick={() => ctx.open('limits')}>Review limit configuration</button></p>}
    {(kills?.items ?? []).length > 0 && <><h4>Kill switches on</h4><ul>{kills!.items.map((k: Row) => <li key={k.id}><b>{k.scope.toLowerCase()} {k.target_name}</b> — {k.reason} <small className="cfg-note">({k.automatic ? 'automatic' : k.engaged_by}, {when(k.engaged_at)})</small></li>)}</ul></>}
    <h4>Account coverage</h4>
    <div className="intel-bar"><input aria-label="Search accounts" placeholder={`Search ${l.accounts.length} accounts…`} value={q} onChange={e => setQ(e.target.value)} />
      <label className="intel-check"><input type="checkbox" checked={gaps} onChange={e => setGaps(e.target.checked)} /> Only accounts without their own limits</label>
      <button onClick={() => goto('Portfolio', 'accounts')}>View portfolio accounts</button></div>
    <div className="cfg-scroll"><table className="cfg-table compact intel-table"><thead><tr><th>Account</th><th>Server</th><th>Own limits</th><th>Kill switch</th><th>Equity</th><th>Today</th><th>Drawdown</th><th>Gross exposure</th></tr></thead><tbody>
      {cover.map(([id, n, g]) => { const a = expo.get(id) as Row | undefined, c = limitsOf(id);
        return <tr key={id}><td>{n}</td><td><small>{g}</small></td>
          <td><button className="link" onClick={() => ctx.open('limits')}>{c ? c : <span className="rl-none">none · firm only</span>}</button></td>
          <td>{killed(id) ? <button className="link" onClick={() => ctx.open('kill')}>{pill('on', 'live')}</button> : '–'}</td>
          <td>{a ? money(a.equity, a.currency) : '–'}</td><td className={a && Number(a.day_pnl) < 0 ? 'down' : 'up'}>{a ? money(a.day_pnl, a.currency) : '–'}</td>
          <td>{a ? `${a.drawdown_pct}%` : '–'}</td><td>{a ? money(a.gross, a.currency) : <small className="cfg-note">flat or not valued</small>}</td></tr>; })}
      {!cover.length && <tr><td colSpan={8} className="cfg-note">No accounts match.</td></tr>}</tbody></table></div>
    <p className="cfg-note">"Own limits" counts enabled limits set on the account itself; firm limits apply to every account. Account totals can combine paper and broker positions. Open an individual risk check to see its order mode, recorded inputs and applicable limits.</p>
  </section>;
}

function KillSwitches({ ctx }: { ctx: Ctx }) {
  const [history, setHistory] = useState(false), [data, error, reload] = useData<Row>(`trading/risk/kill-switches${history ? '?history=true' : ''}`, 15_000, [history]);
  const l = Lists();
  const [f, setF] = useState<Row | null>(null), [err, setErr] = useState(''), [msg, setMsg] = useState('');
  const [rel, setRel] = useState<{ id: string; reason: string } | null>(null);
  const on = (data?.items ?? []).filter((k: Row) => k.engaged);
  const count = (id: string) => on.filter((k: Row) => k.target_id === id).length;
  // One kill switch per ticked target (0.69.2): same list as Limits, so 100+ accounts stay manageable.
  const engage = async (e: FormEvent) => { e.preventDefault(); if (!f) return; setErr('');
    const ids: (string | null)[] = f.scope === 'FIRM' ? [null] : f.picked;
    if (!ids.length) { setErr('Tick at least one target.'); return; }
    let done = 0;
    try { for (const id of ids) { await api('trading/risk/kill-switches', 'POST', { scope: f.scope, target_id: id, reason: f.reason }); done++; }
      setF(null); setMsg(`Kill switch on for ${done} target${done === 1 ? '' : 's'}: new orders there are refused.`); }
    catch (x) { setErr(`${done} of ${ids.length} engaged; stopped at: ${(x as Error).message}`); }
    reload(); };
  const release = async (e: FormEvent) => { e.preventDefault(); if (!rel) return;
    try { await api(`trading/risk/kill-switches/${rel.id}/release`, 'POST', { reason: rel.reason }); setRel(null); setMsg('Released.'); reload(); } catch (x) { setErr((x as Error).message); } };
  return <section className="intel">
    <div className="intel-bar">{(ctx.canOps || ctx.canRisk) && <button className="danger" onClick={() => setF({ scope: 'ACCOUNT', picked: [], reason: '' })}>Engage a kill switch</button>}
      <label className="intel-check"><input type="checkbox" checked={history} onChange={e => setHistory(e.target.checked)} /> Show released</label></div>
    <Msg error={error || err} notice={msg} />
    {f && <form className="cfg-form intel-edit" onSubmit={engage}>
      <Field label="Scope"><Choice label="Kill scope" value={f.scope} options={SCOPES} onChange={v => setF({ ...f, scope: v, picked: [] })} /></Field>
      {f.scope !== 'FIRM' && <div className="rl-split firm"><TargetList all={targetsOf(f.scope, l)} picked={f.picked} setPicked={p => setF({ ...f, picked: p })} count={count} flag="Not stopped" zero="–" /></div>}
      {f.scope === 'FIRM' && <p className="cfg-error">Firm-wide: every account, strategy and instrument stops taking new orders.</p>}
      <Field label="Reason"><input aria-label="Kill reason" required minLength={5} value={f.reason} onChange={e => setF({ ...f, reason: e.target.value })} /></Field>
      <div className="cfg-actions"><button className="danger">Stop new orders{f.scope !== 'FIRM' && f.picked.length ? ` (${f.picked.length})` : ''}</button><button type="button" onClick={() => setF(null)}>Cancel</button></div></form>}
    <table className="cfg-table compact intel-table"><thead><tr><th>State</th><th>Scope</th><th>Which</th><th>Reason</th><th>By</th><th>Since</th><th /></tr></thead><tbody>
      {(data?.items ?? []).map((k: Row) => <tr key={k.id}><td>{k.engaged ? pill('on', 'live') : <small>released by {k.released_by}: {k.release_reason}</small>}</td>
        <td>{k.scope.toLowerCase()}</td><td>{k.target_name}</td><td>{k.reason}</td><td>{k.automatic ? 'automatic (loss limit)' : k.engaged_by}</td><td><small>{when(k.engaged_at)}</small></td>
        <td>{k.engaged && ctx.canRisk && (rel?.id === k.id
          ? <form className="intel-inline" onSubmit={release}><input aria-label="Release reason" required minLength={5} autoFocus placeholder="Reason for releasing" value={rel!.reason} onChange={e => setRel({ id: k.id, reason: e.target.value })} />
              <button className="primary">Release</button><button type="button" onClick={() => setRel(null)}>Cancel</button></form>
          : <button onClick={() => setRel({ id: k.id, reason: '' })}>Release</button>)}</td></tr>)}
      {data && !(data.items ?? []).length && <tr><td colSpan={7} className="cfg-note">No kill switch is on.</td></tr>}</tbody></table>
    <p className="cfg-note">A kill switch stops new orders in its scope. An operator's Flatten (Portfolio › Positions) still closes positions. Releasing needs the Risk approver role and a reason; a loss-limit stop is engaged automatically and released by a person.</p>
  </section>;
}

/** Targets of a scope as [id, label, group]; accounts grouped by broker server (shared by Limits and Kill switches). */
function targetsOf(scope: string, l: ReturnType<typeof Lists>): [string, string, string][] {
  return scope === 'ACCOUNT' ? l.accounts.map((a: Row) => [a.id, `${a.code}${a.name && a.name !== a.code ? ' · ' + a.name : ''}`, `${a.connection_name ?? a.connection_code ?? 'Server'} · ${a.environment}`])
    : scope === 'STRATEGY' ? l.strategies.map((x: Row) => [x.id, x.code, 'Strategies']) : scope === 'INSTRUMENT' ? l.instruments.map((i: Row) => [i.id, i.symbol, i.asset_class ?? 'Instruments'])
    : scope === 'DEPLOYMENT' ? l.deployments.map((d: Row) => [d.id, depName(d), d.account_code ?? 'Deployments'])
    : scope === 'DESK' ? l.desks.map((d: Row) => [d.id, d.name, 'Desks']) : scope === 'BROKER' ? l.providers.map((p: Row) => [p.id, p.name ?? p.code, 'Brokers'])
    : scope === 'USER' ? l.users.map((u: Row) => [u.id, u.username, 'Users']) : [];
}

/** Searchable list of targets grouped by server; tick one, many or a whole group; click a name to pick only it.
 *  `count` shows a number per target (limits set, kill switches on); `flag` filters to the ones with none. */
function TargetList({ all, picked, setPicked, count, flag, zero = 'none' }: { all: [string, string, string][]; picked: string[]; setPicked: (p: string[]) => void;
  count: (id: string) => number; flag: string; zero?: string }) {
  const [q, setQ] = useState(''), [only, setOnly] = useState(false);
  const shown = all.filter(([id, n, g]) => (!q || `${n} ${g}`.toLowerCase().includes(q.toLowerCase())) && (!only || !count(id)));
  const groups = [...new Set(shown.map(x => x[2]))];
  const toggle = (ids: string[], on: boolean) => setPicked(on ? [...new Set([...picked, ...ids])] : picked.filter(x => !ids.includes(x)));
  return <aside className="rl-list" aria-label="Choose who">
    <div className="rl-find"><input aria-label="Search targets" placeholder={`Search ${all.length}…`} value={q} onChange={e => setQ(e.target.value)} />
      <label><input type="checkbox" checked={only} onChange={e => setOnly(e.target.checked)} /> {flag}</label></div>
    <small className="cfg-note">{picked.length ? `${picked.length} ticked · ` : ''}{shown.length} shown{picked.length ? <> · <button type="button" className="link" onClick={() => setPicked([])}>clear</button></> : null}</small>
    <div className="rl-scroll">{groups.map(g => { const ids = shown.filter(x => x[2] === g).map(x => x[0]), allOn = ids.every(id => picked.includes(id));
      return <div key={g} className="rl-group"><label className="rl-ghead"><input type="checkbox" aria-label={`All of ${g}`} checked={allOn} onChange={e => toggle(ids, e.target.checked)} /> <b>{g}</b> <small>{ids.length}</small></label>
        {shown.filter(x => x[2] === g).map(([id, n]) => <label key={id} className={`rl-item ${picked.includes(id) ? 'on' : ''}`}>
          <input type="checkbox" aria-label={n} checked={picked.includes(id)} onChange={e => toggle([id], e.target.checked)} />
          <span onClick={e => { e.preventDefault(); setPicked([id]); }}>{n}</span><small className={count(id) || zero !== 'none' ? '' : 'rl-none'}>{count(id) ? (zero === 'none' ? count(id) : 'on') : zero}</small></label>)}</div>; })}
      {!shown.length && <p className="cfg-note">Nothing matches.</p>}</div>
  </aside>;
}

/** Limits (0.69.1, owner: "10+ brokers, 100+ accounts must not be confusing"): a searchable list of targets grouped
 *  by broker server, with the limit count and a "no limits" filter; tick one or many (or a whole server); every limit
 *  kind in one grid; one reason, one save. One target: the grid shows its values (empty = remove). Several: only the
 *  values you fill are set on all of them, the rest stays as it is. Values stay strings (exact decimals). */
function Limits({ ctx }: { ctx: Ctx }) {
  const [data, error, reload] = useData<Row>('trading/risk/limits', 30_000);
  const l = Lists();
  const allKinds: Row = data?.kinds ?? {};
  const items: Row[] = data?.items ?? [];
  // Unit of each value (0.69.4); "account currency" becomes the account's own currency where the account is known.
  const unit = (k: string, accountId?: string | null) => { const u = String(data?.units?.[k] ?? ''); const ccy = accountId && l.accounts.find((a: Row) => a.id === accountId)?.base_currency;
    return u === 'account currency' && ccy ? ccy : u; };
  const [scope, setScope] = useState('ACCOUNT'), [view, setView] = useState<'edit' | 'all'>('edit');
  // Firm-wide totals (1.8.0, G16) exist only at the Firm scope.
  const kinds: Row = Object.fromEntries(Object.entries(allKinds).filter(([k]) => (scope === 'FIRM' || !k.startsWith('MAX_FIRM_')) && !FACTOR_KINDS.includes(k)));
  const [picked, setPicked] = useState<string[]>([]);
  const [draft, setDraft] = useState<Record<string, { value: string; enabled: boolean }>>({});
  const [reason, setReason] = useState(''), [err, setErr] = useState(''), [msg, setMsg] = useState(''), [busy, setBusy] = useState(false);
  const all = targetsOf(scope, l);
  const of = (sc: string, t: string) => items.filter(x => x.scope === sc && (sc === 'FIRM' || x.target_id === t));
  const count = (t: string) => of(scope, t).length;
  const targets = scope === 'FIRM' ? [''] : picked;
  const one = targets.length === 1;
  const existing: Record<string, Row> = one ? Object.fromEntries(of(scope, targets[0]).map(x => [x.kind, x])) : {};
  const firm: Record<string, Row> = Object.fromEntries(of('FIRM', '').map(x => [x.kind, x]));
  const key = `${scope}:${targets.join(',')}:${items.map(x => x.id + x.version).join(',')}`;
  useEffect(() => { setDraft(Object.fromEntries(Object.keys(kinds).map(k => [k, { value: existing[k]?.value ?? '', enabled: existing[k]?.enabled ?? true }]))); setErr(''); }, [key, Object.keys(kinds).length]);   // eslint-disable-line react-hooks/exhaustive-deps
  const changes = Object.keys(kinds).filter(k => { const d = draft[k], e = existing[k]; if (!d) return false;
    if (!one) return d.value.trim() !== '';   // several targets: only filled values are set
    return e ? (d.value.trim() === '' || d.value.trim() !== String(e.value) || d.enabled !== e.enabled) : d.value.trim() !== ''; });
  const save = async (e: FormEvent) => {
    e.preventDefault(); setErr(''); setMsg('');
    if (!targets.length) { setErr('Tick who the limits are for.'); return; }
    setBusy(true); let done = 0; const waiting: string[] = [];
    try {
      for (const t of targets) {
        const ex: Record<string, Row> = Object.fromEntries(of(scope, t).map(x => [x.kind, x]));
        for (const k of changes) {
          const d = draft[k], value = d.value.trim(), cur = ex[k], body = { scope, target_id: t || null, kind: k, value, enabled: d.enabled, note: cur?.note ?? '', reason };
          let r: any = null;
          if (cur && value === '') r = await api(`trading/risk/limits/${cur.id}?reason=${encodeURIComponent(reason)}`, 'DELETE');
          else if (cur) { if (String(cur.value) === value && cur.enabled === d.enabled) continue; r = await api(`trading/risk/limits/${cur.id}`, 'PUT', { ...body, version: cur.version }); }
          else r = await api('trading/risk/limits', 'POST', body);
          if (r?.change_request) waiting.push(r.change_request.summary); else done++;
        }
      }
      setMsg(`Saved ${done} change${done === 1 ? '' : 's'}${targets.length > 1 ? ` on ${targets.length} targets` : ''}.`
        + (waiting.length ? ` ${waiting.length} loosening${waiting.length === 1 ? '' : 's'} of a LIVE limit wait${waiting.length === 1 ? 's' : ''} for a second Risk approver under Approvals: ${waiting.join('; ')}.` : ''));
      setReason(''); reload();
    } catch (x) { setErr(`${(x as Error).message}${done ? ` (${done} change(s) saved before this)` : ''}`); reload(); } finally { setBusy(false); }
  };
  return <section className="intel rl">
    <details className="rl-profiles"><summary>Fill from a profile · governance</summary><RiskProfiles canRisk={!!ctx.canRisk} onApplied={reload} /></details>
    <div className="intel-bar rl-bar">
      <div role="tablist" aria-label="Limits view" className="rl-views">{([['edit', 'Set limits'], ['all', `All limits (${items.length})`]] as const).map(([v, t]) =>
        <button key={v} role="tab" aria-selected={view === v} onClick={() => setView(v)}>{t}</button>)}</div>
      {view === 'edit' && <div role="radiogroup" aria-label="Limits for" className="rl-scopes">{LIMIT_SCOPES.map(([v, t]) =>
        <button key={v} type="button" role="radio" aria-checked={scope === v} onClick={() => { setScope(v); setPicked([]); }}>{t.replace(' (everything)', '')}</button>)}</div>}
    </div>
    <Msg error={error || err} notice={msg} />
    {view === 'edit' ? <div className={`rl-split ${scope === 'FIRM' ? 'firm' : ''}`}>
      {scope !== 'FIRM' && <TargetList all={all} picked={picked} setPicked={setPicked} count={count} flag="No limits" />}
      <form className="rl-form" onSubmit={save} aria-label="Set limits">
        <p className="rl-who">{scope === 'FIRM' ? <b>Firm — applies to everything</b> : !targets.length ? 'Tick who the limits are for (click a name to open just that one).'
          : one ? <b>{all.find(x => x[0] === targets[0])?.[1]}</b> : <><b>{targets.length} {scope.toLowerCase()}s</b> · values you fill are set on all of them; empty fields leave each as it is</>}</p>
        <table className="cfg-table compact intel-table rl-grid"><thead><tr><th>Limit</th><th>Value</th><th>Unit</th><th>In force</th><th>Firm</th>{one && <th>Last change</th>}</tr></thead><tbody>
          {Object.entries(kinds).map(([k, label]) => { const d = draft[k] ?? { value: '', enabled: true }, ex = existing[k];
            return <tr key={k} className={changes.includes(k) ? 'rl-dirty' : ''}><td><b className="rl-code">{k}</b><br /><small className="cfg-note">{label as string}</small></td>
              <td><input aria-label={`${label as string} value`} inputMode="decimal" disabled={!ctx.canRisk || !targets.length} placeholder={one || scope === 'FIRM' ? 'no limit' : 'unchanged'} value={d.value}
                onChange={e => setDraft(x => ({ ...x, [k]: { ...d, value: e.target.value } }))} /></td>
              <td><small className="rl-unit">{unit(k, scope === 'ACCOUNT' && one ? targets[0] : null)}</small></td>
              <td><input type="checkbox" aria-label={`${label as string} in force`} disabled={!ctx.canRisk || d.value.trim() === ''} checked={d.enabled}
                onChange={e => setDraft(x => ({ ...x, [k]: { ...d, enabled: e.target.checked } }))} /></td>
              <td><small>{scope !== 'FIRM' && firm[k] ? String(firm[k].value) : '—'}</small></td>
              {one && <td><small>{ex ? `${when(ex.updated_at)} · ${ex.updated_by}` : ''}</small></td>}</tr>; })}
        </tbody></table>
        {ctx.canRisk && <div className="intel-bar rl-save">
          <input aria-label="Reason for these changes" placeholder="Reason (audit log, at least 5 characters)" minLength={5} required value={reason} onChange={e => setReason(e.target.value)} />
          <button className="primary" disabled={busy || !changes.length || !targets.length || reason.trim().length < 5}>Save{targets.length > 1 ? ` for ${targets.length}` : ''}</button>
          <button type="button" disabled={!changes.length} onClick={() => setDraft(Object.fromEntries(Object.keys(kinds).map(k => [k, { value: existing[k]?.value ?? '', enabled: existing[k]?.enabled ?? true }])))}>Undo</button></div>}
      </form>
    </div> : <table className="cfg-table compact intel-table"><thead><tr><th>Scope</th><th>Which</th><th>Limit</th><th>Value</th><th>State</th><th>Changed</th></tr></thead><tbody>
      {items.map((x: Row) => <tr key={x.id} className="rl-row" tabIndex={0} title="Open these limits" onClick={() => { setScope(x.scope); setPicked(x.target_id ? [x.target_id] : []); setView('edit'); }}>
        <td>{x.scope.toLowerCase()}</td><td>{x.target_name ?? 'Firm'}</td><td><b className="rl-code">{x.kind}</b>{allKinds[x.kind] ? <><br /><small className="cfg-note">{allKinds[x.kind]}</small></> : null}</td><td><b>{x.value}</b> <small className="rl-unit">{unit(x.kind, x.scope === 'ACCOUNT' ? x.target_id : null)}</small></td>
        <td>{x.enabled ? pill('in force', 'ok') : pill('off', 'off')}</td><td><small>{when(x.updated_at)} · {x.updated_by}</small></td></tr>)}
      {data && !items.length && <tr><td colSpan={6} className="cfg-note">No limits yet.</td></tr>}</tbody></table>}
    <p className="cfg-note">The tightest limit of each kind applies (firm, account, strategy, instrument, deployment). Orders that reduce a position skip the position, exposure and loss limits. Breaching an account's daily-loss or drawdown limit engages its kill switch automatically.</p>
    <FactorLimits ctx={ctx} items={items.filter(x => FACTOR_KINDS.includes(x.kind))} kinds={allKinds} units={data?.units ?? {}} reload={reload} />
  </section>;
}

const FACTOR_KINDS = ['MAX_FACTOR_GROSS', 'MAX_FACTOR_NET', 'MAX_OPTION_DELTA', 'MAX_OPTION_GAMMA', 'MAX_OPTION_VEGA'];

/** 1.17.0 (S-5.2, S-5.3): firm-wide limits on one risk factor (a currency, asset class, underlying or sector) and on an
 *  underlying's option greeks. Each names its factor, so they are listed and added here rather than in the grid. */
function FactorLimits({ ctx, items, kinds, units, reload }: { ctx: Ctx; items: Row[]; kinds: Row; units: Row; reload: () => void }) {
  const [f, setF] = useState<Row>({ kind: 'MAX_FACTOR_NET', type: 'CURRENCY', name: '', value: '', reason: '' }), [err, setErr] = useState(''), [msg, setMsg] = useState('');
  const add = async (e: FormEvent) => {
    e.preventDefault(); setErr(''); setMsg('');
    try { await api('trading/risk/limits', 'POST', { scope: 'FIRM', kind: f.kind, factor: `${f.kind.startsWith('MAX_OPTION_') ? 'UNDERLYING' : f.type}:${f.name.trim().toUpperCase()}`,
      value: f.value, reason: f.reason }); setMsg('Factor limit added.'); setF({ ...f, name: '', value: '', reason: '' }); reload(); }
    catch (x) { setErr((x as Error).message); }
  };
  return <section aria-label="Factor and option limits"><h4>Factor and option limits (firm)</h4><Msg error={err} notice={msg} />
    <Table cols={[['Limit', r => <><b className="rl-code">{r.kind}</b><br /><small className="cfg-note">{kinds[r.kind]}</small></>], ['Factor', r => <code>{r.factor}</code>],
      ['Value', r => <><b>{r.value}</b> <small className="rl-unit">{units[r.kind]}</small></>], ['State', r => r.enabled ? pill('in force', 'ok') : pill('off', 'off')],
      ['', r => ctx.canRisk ? <button onClick={async () => { const why = prompt('Reason for removing this limit (audit log)') ?? ''; if (why.trim().length < 5) return;
        try { await api(`trading/risk/limits/${r.id}?reason=${encodeURIComponent(why)}`, 'DELETE'); reload(); } catch (x) { setErr((x as Error).message); } }}>Remove</button> : null]]}
      rows={items} empty="No factor or option limit." rowKey={r => r.id} />
    {ctx.canRisk && <form className="cfg-form" onSubmit={add} aria-label="Add factor limit">
      <div className="cfg-pair"><Field label="Limit"><select aria-label="Factor limit kind" value={f.kind} onChange={e => setF({ ...f, kind: e.target.value })}>
        {FACTOR_KINDS.map(k => <option key={k} value={k}>{k} — {kinds[k] ?? ''}</option>)}</select></Field>
        {!f.kind.startsWith('MAX_OPTION_') && <Field label="Factor type"><select aria-label="Factor type" value={f.type} onChange={e => setF({ ...f, type: e.target.value })}>
          {[['CURRENCY', 'Currency'], ['ASSET_CLASS', 'Asset class'], ['UNDERLYING', 'Underlying'], ['SECTOR', 'Sector']].map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select></Field>}
        <Field label={f.kind.startsWith('MAX_OPTION_') ? 'Underlying' : 'Factor'} hint="e.g. EUR, FX, NIFTY"><input aria-label="Factor name" required value={f.name} onChange={e => setF({ ...f, name: e.target.value })} /></Field>
        <Field label="Value" hint={String(units[f.kind] ?? '')}><input aria-label="Factor limit value" required inputMode="decimal" value={f.value} onChange={e => setF({ ...f, value: e.target.value })} /></Field></div>
      <Field label="Reason (audit log)"><input aria-label="Factor limit reason" required minLength={5} value={f.reason} onChange={e => setF({ ...f, reason: e.target.value })} /></Field>
      <div className="cfg-actions"><button className="primary">Add limit</button></div></form>}
    <p className="cfg-note">Counted across every account in the firm currency, with working orders, before each order. An FX pair is long its base currency and short its quote currency.
      Greek limits count options and linear positions in the same underlying (delta in units of the underlying).</p></section>;
}

/** 1.17.0 (S-5.2): exposure per risk factor across all accounts, and the EWMA correlation of what is held. */
function Factors() {
  const [mode, setMode] = useState('BROKER'), [data, error] = useData<Row>(`trading/risk/factors?mode=${mode}`, 60_000, [mode]);
  const m = data?.correlation?.matrix, names = m ? Object.keys(m) : [];
  return <section className="intel" aria-label="Factor exposure">
    <div className="intel-bar"><Choice label="Factor book" value={mode} options={[['BROKER', 'Broker'], ['PAPER', 'Paper']]} onChange={setMode} /></div>
    <Msg error={error} />
    {(data?.problems ?? []).map((p: string) => <p key={p} className="cfg-error">{p}</p>)}
    <Table cols={[['Factor', r => <code>{r.factor}</code>], ['Net', r => <span className={Number(r.net) >= 0 ? 'up' : 'down'}>{money(r.net, data?.currency)}</span>], ['Gross', r => money(r.gross, data?.currency)], ['Positions', r => r.positions]]}
      rows={data?.factors ?? []} loading={!data} empty="No open positions." rowKey={r => r.factor} />
    <h4>Correlation of held instruments (EWMA, λ {data?.correlation?.lambda}, {data?.correlation?.timeframe})</h4>
    {m ? <table className="cfg-table compact intel-table" aria-label="Correlation"><thead><tr><th />{names.map(n => <th key={n}>{n}</th>)}</tr></thead><tbody>
      {names.map(a => <tr key={a}><th>{a}</th>{names.map(b => <td key={b}>{m[a][b] == null ? '–' : Number(m[a][b]).toFixed(2)}</td>)}</tr>)}</tbody></table>
      : <p className="cfg-note">{data?.correlation?.note ?? 'No correlation yet.'}</p>}
    <p className="cfg-note">Values at the live mid in the firm currency. Options count their premium value here; their delta is under Options risk.</p></section>;
}

/** 1.17.0 (S-5.3): greeks and a spot × volatility grid per underlying. */
function OptionsRisk() {
  const [mode, setMode] = useState('BROKER'), [data, error] = useData<Row>(`trading/risk/options?mode=${mode}`, 60_000, [mode]);
  return <section className="intel" aria-label="Options risk">
    <div className="intel-bar"><Choice label="Options book" value={mode} options={[['BROKER', 'Broker'], ['PAPER', 'Paper']]} onChange={setMode} /></div>
    <Msg error={error} />
    {(data?.unpriced ?? []).map((p: string) => <p key={p} className="cfg-error">Not counted: {p}</p>)}
    {(data?.underlyings ?? []).map((u: Row) => <div key={u.underlying}>
      <h4>{u.underlying} · spot {u.spot}</h4>
      <Kpis items={[['Delta (units)', u.delta_units.toFixed(1)], ['Delta (lots)', u.delta_lots.toFixed(2)], ['Gamma (units/pt)', u.gamma_units.toFixed(4)], ['Vega (per vol pt)', u.vega.toFixed(2)], ['Theta (per day)', u.theta.toFixed(2)]]} />
      <table className="cfg-table compact intel-table" aria-label={`Scenario grid ${u.underlying}`}><thead><tr><th>Spot \ Vol</th>{[-10, -5, 0, 5, 10].map(v => <th key={v}>{v > 0 ? '+' : ''}{v} pts</th>)}</tr></thead><tbody>
        {[-5, -2, -1, 0, 1, 2, 5].map(sp => <tr key={sp}><th>{sp > 0 ? '+' : ''}{sp}%</th>{[-10, -5, 0, 5, 10].map(vp => { const c = u.grid.find((g: Row) => g.spot_pct === sp && g.vol_pts === vp);
          return <td key={vp} className={Number(c?.pnl) >= 0 ? 'up' : 'down'}>{c?.pnl}</td>; })}</tr>)}</tbody></table></div>)}
    {data && !(data.underlyings ?? []).length && <p className="cfg-note">No priced option positions.</p>}
    <p className="cfg-note">Black-76 on the underlying's price, implied volatility from each option's own price, no interest. A model estimate: broker margin and greeks may differ.</p></section>;
}

function Decisions() {
  const { accounts } = Lists();
  const [filter, setFilter] = useState('');
  const [account, setAccount] = useState('');
  const [q, setQ] = useState('');
  const focus = useRiskOrder();
  const [selected, setSelected] = useState<string | null>(null);
  useEffect(() => {
    setFilter('');
    setAccount('');
    setQ('');
    setSelected(null);
  }, [focus]);
  const query = new URLSearchParams({ limit: '200' });
  if (filter) query.set('approved', filter);
  if (account) query.set('account_id', account);
  if (focus) query.set('order_id', focus);
  const [data, error, reload] = useData<Row>(`trading/risk/decisions?${query}`, 20_000);
  const all: Row[] = data?.items ?? [];
  // Text search over the loaded checks: symbol, account, strategy or a refusal reason (e.g. MAX_VAR_PCT).
  const rows = q ? all.filter(d => `${d.symbol} ${d.account_code} ${d.strategy_code ?? ''} ${JSON.stringify(d.reasons ?? [])}`.toLowerCase().includes(q.toLowerCase())) : all;
  const detail = rows.find(row => row.id === selected);
  return <section className="intel">
    {focus && <div className="intel-bar"><strong>Risk checks for the linked order</strong><button onClick={clearRiskOrder}>Show all orders</button></div>}
    <div className="intel-bar">
      <select aria-label="Decision filter" value={filter} onChange={e => { setFilter(e.target.value); setSelected(null); }}><option value="">All outcomes</option><option value="false">Refused</option><option value="true">Approved</option></select>
      {!focus && <select aria-label="Risk account" value={account} onChange={e => { setAccount(e.target.value); setSelected(null); }}>
        <option value="">All accounts</option>{accounts.map((a: Row) => <option key={a.id} value={a.id}>{a.code} · {a.environment}</option>)}
      </select>}
      <input aria-label="Search risk checks" placeholder="Search symbol, account, reason…" value={q} onChange={e => setQ(e.target.value)} />
      <button onClick={reload}>Reload checks</button>
      {data && <small className="cfg-note">{rows.length} shown{q ? ` of ${all.length}` : ''} · latest 200 matching checks</small>}
    </div>
    <Msg error={error} />
    {!data && !error && <p role="status">Loading risk checks…</p>}
    {data && <div className="cfg-scroll"><table className="cfg-table compact intel-table"><thead><tr><th>Time</th><th>Result</th><th>Reasons</th><th>Account</th><th>Instrument</th><th>Side</th><th>Requested</th><th>Strategy</th><th /></tr></thead><tbody>
      {rows.map(d => <tr key={d.id}><td><small>{when(d.at)}</small></td><td>{d.approved ? pill('approved', 'ok') : pill('refused', 'live')}</td><td><Reasons list={d.reasons} /></td>
        <td>{d.account_code}</td><td>{d.symbol}</td><td>{d.side}</td><td>{d.requested_qty}</td><td>{d.strategy_code ?? '—'}</td>
        <td><button onClick={() => setSelected(d.id)}>Inspect check</button></td></tr>)}
      {!rows.length && <tr><td colSpan={9} className="cfg-note">{focus && !q && !filter ? 'Risk checks for the linked order are unavailable.' : 'No risk checks match this selection.'}</td></tr>}</tbody></table></div>}
    {detail && <RiskCheckDetail row={detail} close={() => setSelected(null)} />}
  </section>;
}

function RiskCheckDetail({ row, close }: { row: Row; close: () => void }) {
  const input = row.inputs ?? {};
  const mode = input.mode ?? row.order_mode;
  const quote = input.quote;
  const limits = Object.entries(input.limits ?? {});
  return <FloatingWindow storageKey="corei.risk.check.v1" title={`Risk check · ${row.symbol} · ${row.account_code}`} onClose={close}
    footer={<div className="cfg-actions">
      {row.order_id && <button onClick={() => { close(); openOrder(row.order_id); }}>Inspect order</button>}
      <button onClick={close}>Close</button>
    </div>}>
    <div className="intel">
      <p><strong>{row.approved ? 'Approved' : 'Refused'}</strong> · {when(row.at)} · {mode === 'BROKER' ? ['Broker', input.environment].filter(Boolean).join(' ') : mode === 'PAPER' ? 'Paper' : 'Mode unavailable'}</p>
      <p>{row.side} · requested {row.requested_qty} · approved quantity {row.approved_qty ?? '—'}</p>
      <p className="cfg-note">Position {input.position_before ?? '—'} → {input.position_after ?? '—'}{input.reduce_only === true ? ' · reduces position' : ''}</p>
      <Reasons list={row.reasons} />
      {quote && <p className="cfg-note">Quote {[quote.broker_symbol, quote.source].filter(Boolean).join(' · ')} · mid {quote.mid ?? '—'} · {quote.age_seconds ?? '—'} s old at check (limit {quote.max_age_seconds} s) · received {when(quote.received_at)}</p>}
      <h4>Applicable limits at check time</h4>
      {limits.length > 0 ? <div className="cfg-scroll"><table className="cfg-table compact"><thead><tr><th>Limit</th><th>Measured</th><th>Threshold</th><th>Scope</th><th>Result</th></tr></thead>
        <tbody>{limits.map(([kind, threshold]) => {
          const measured = input.evaluated_limits?.[kind];
          return <tr key={kind}><td>{kind}</td><td>{measured?.value ?? '—'}</td><td>{String(threshold)}</td><td>{measured?.scope ?? '—'}</td>
            <td>{measured ? measured.breached ? 'Breached' : 'Within limit' : 'Evaluation unrecorded'}</td></tr>;
        })}</tbody></table></div> : <p className="cfg-note">{input.limits ? 'No enabled limits applied to this order.' : 'Applicable limits were not recorded.'}</p>}
      <details><summary>All recorded inputs</summary><pre className="risk-check-evidence">{JSON.stringify(input, null, 2)}</pre></details>
    </div>
  </FloatingWindow>;
}

function Exposure() {
  const [data, error] = useData<Row>('trading/risk/exposure', 20_000);
  return <section className="intel"><Msg error={error} />
    <table className="cfg-table compact intel-table"><thead><tr><th>Account</th><th>Instrument</th><th>Net</th><th>Gross</th></tr></thead><tbody>
      {(data?.instruments ?? []).map((e: Row) => <tr key={e.account_id + e.instrument_id}><td>{e.account_code}</td><td>{e.symbol}</td><td className={Number(e.net) >= 0 ? 'up' : 'down'}>{money(e.net, e.currency)}</td><td>{money(e.gross, e.currency)}</td></tr>)}
      {data && !(data.instruments ?? []).length && <tr><td colSpan={4} className="cfg-note">No open positions.</td></tr>}</tbody></table>
    <p className="cfg-note">Position value at the live mid, converted to the account's currency with collected FX pairs. The exposure table covers positions that can be valued in the account currency. Review valuation warnings in Portfolio.</p></section>;
}

export function RiskView() {
  const sections: Section[] = [
    // 1.28.0 risk intelligence: the cockpit first; every earlier section is kept.
    { id: 'cockpit', label: 'Risk cockpit', group: 'Overview', hint: 'Utilisation of every watched limit, trading states, approvals, cases and the monitor on one screen.', render: ctx => <RiskCockpit ctx={ctx} /> },
    { id: 'overview', label: 'Dashboard', group: 'Overview', hint: 'Review active controls, today’s refusals and account exposure.', render: ctx => <RiskOverview ctx={ctx} /> },
    { id: 'states', label: 'Trading states', group: 'Work', hint: 'Caution, reducing, halted or flatten per firm, account, strategy, instrument, run, desk, broker or user.', render: ctx => <RiskStates ctx={ctx} /> },
    { id: 'approvals', label: 'Approvals', group: 'Work', hint: 'Playbook steps waiting for a Risk approver, and every step taken.', render: ctx => <RiskApprovals ctx={ctx} /> },
    { id: 'playbooks', label: 'Playbooks', group: 'Work', hint: 'What happens on a warning, breach or signal: notify, cut size, reduce only, cancel, halt, flatten, open a case.', render: ctx => <RiskPlaybooks ctx={ctx} /> },
    { id: 'limit-options', label: 'Limit options', group: 'Work', hint: 'Warning ladder, warn-only, adaptive to volatility, start and end times, manual or strategy orders.', render: ctx => <LimitOptions ctx={ctx} /> },
    { id: 'profile', label: 'Profiles & budgets', group: 'Work', hint: 'Retail, professional or institutional limit sets; risk budgets allocated firm → desk → strategy.', render: ctx => <RiskProfileBudgets ctx={ctx} /> },
    { id: 'whatif', label: 'What-if', group: 'Work', hint: 'Check a trade, a basket or a limit change against the real gate before doing it.', render: () => <RiskWhatIf /> },
    { id: 'cases', label: 'Cases', group: 'Work', hint: 'Every breach and halt as a case: owner, cause, lessons.', render: ctx => <RiskCases ctx={ctx} /> },
    { id: 'utilisation', label: 'Utilisation', group: 'Monitor', hint: 'How close each limit is, with the warning ladder and the projected time to breach.', render: () => <RiskUtilisation /> },
    { id: 'explain', label: 'Explain a refusal', group: 'Monitor', hint: 'Each refusal in plain words, with what to do next.', render: () => <RiskExplain /> },
    { id: 'concentration', label: 'Concentration', group: 'Monitor', hint: 'HHI, effective number of positions and the share of each.', render: () => <RiskConcentration /> },
    { id: 'brokers', label: 'Brokers & liquidity', group: 'Monitor', hint: 'Exposure per broker (counterparty); spread against normal and slippage of what is held.', render: () => <RiskBrokersLiquidity /> },
    { id: 'span', label: 'SPAN margin', group: 'Monitor', hint: 'Indian F&O margin, SPAN-style: 16 scenarios, short-option minimum and exposure margin, with editable parameters.', render: ctx => <RiskSpan ctx={ctx} /> },
    { id: 'correlation', label: 'Correlation', group: 'Monitor', hint: 'How positions move together, diversification ratio, and correlation-aware sizing.', render: () => <RiskCorrelation /> },
    { id: 'models', label: 'Risk models', group: 'Monitor', hint: 'Parametric vs historical VaR, Monte Carlo VaR, VaR backtest (Kupiec, traffic light), stressed VaR, reverse stress, gap risk.', render: () => <RiskModels /> },
    { id: 'risk-attribution', label: 'Risk attribution', group: 'Monitor', hint: 'Realised and open P&L per strategy and manual trading.', render: () => <RiskAttribution /> },
    { id: 'reports', label: 'Risk reports', group: 'Monitor', hint: 'Daily and on-demand reports: breaches, states, refusals, cases, attribution.', render: ctx => <RiskReports ctx={ctx} /> },
    { id: 'risk-settings', label: 'Risk settings', group: 'Configure', hint: 'Risk mode, monitor, degraded behaviour, operational signals, behaviour guard, no-trade windows, square-off, events, reports.', render: ctx => <RiskSettings ctx={ctx} /> },
    { id: 'health', label: 'Monitor health', group: 'Configure', hint: 'Is the continuous risk monitor running and current?', render: ctx => <RiskHealth ctx={ctx} /> },
    { id: 'kill', label: 'Kill switches', group: 'Work', hint: 'Stop new orders for the firm, an account, a strategy, an instrument or one deployment.', render: ctx => <KillSwitches ctx={ctx} /> },
    { id: 'limits', label: 'Limits', group: 'Work', hint: 'Order size and value, position, working orders, orders per minute, daily loss, drawdown, exposure, margin, leverage, VaR, price deviation — per scope.', render: ctx => <Limits ctx={ctx} /> },
    { id: 'decisions', label: 'Risk checks', group: 'Monitor', hint: 'Every pre-trade check with its result and reasons.', render: () => <Decisions /> },
    { id: 'exposure', label: 'Exposure', group: 'Monitor', hint: 'Net and gross position value per account and instrument.', render: () => <Exposure /> },
    { id: 'factors', label: 'Factors & correlation', group: 'Monitor', hint: 'Exposure per currency, asset class, underlying and sector across all accounts; correlation of what is held.', render: () => <Factors /> },
    { id: 'options-risk', label: 'Options risk', group: 'Monitor', hint: 'Delta, gamma, vega, theta and a spot × volatility grid per underlying.', render: () => <OptionsRisk /> },
    { id: 'var', label: 'VaR and margin', group: 'Monitor', hint: 'How much each account could lose in a bad bar, and the margin in use.', render: ctx => <VarMargin ctx={ctx} /> },
    { id: 'stress', label: 'Stress tests', group: 'Monitor', hint: 'Today\'s positions under price shocks: everything, an asset class, a currency or one symbol.', render: ctx => <Stress ctx={ctx} /> },
    { id: 'trading-day', label: 'Trading day & firm', group: 'Configure', hint: 'When the daily loss resets; the firm-wide currency; how fresh the broker’s permission must be.',
      render: ctx => <SettingsForm canEdit={ctx.canRisk} fields={['trading_day_timezone', 'trading_day_start', 'firm_currency', 'permission_max_age_hours']} intro={'Firm-wide limits (Risk › Limits, Firm scope) add up every account in the firm reporting currency; they cannot be set until it is chosen. LIVE orders need the broker’s own, recent word that the account may trade (MT5 book read, Upstox login). '
        + 'Daily loss = realised P&L since the trading day began + the change in open positions’ unrealised P&L since then (from the minute equity record). '
        + 'Examples: Asia/Kolkata 09:00 for an Indian desk, America/New_York 17:00 for the FX rollover, UTC 00:00 for crypto. Default UTC 00:00.'} /> },
    { id: 'var-settings', label: 'VaR settings', group: 'Configure', hint: 'Confidence, horizon and look-back of the VaR.', render: ctx => <SettingsForm canEdit={ctx.canRisk} fields={['var_confidence', 'var_timeframe', 'var_lookback_bars']} /> },
    { id: 'formulas', label: 'Calculations & formulas', group: 'Configure', hint: 'Every pre-trade check: limits, loss and drawdown, exposure, margin and leverage, price deviation, stale price, VaR, ES and stress.', render: () => <Formulas stage="Risk" /> },
    { id: 'graphs', label: 'Calculation graphs', group: 'Configure', hint: 'Draft, test, approve and put to use your own risk checks: an approved graph bound to the firm, an account, a run, a desk, a strategy or an instrument refuses new risk in the pre-trade gate (or only warns, if advisory).', render: ctx => <GraphWorkbench ctx={ctx} purposes={['RISK_CHECK']} /> },
  ];
  return <StageShell view="Risk" sections={sections} defaultSection="cockpit" />;
}

/* ---------- Stage 6 · Portfolio ---------- */

function Accounts({ ctx }: { ctx: Ctx }) {
  const [data, error, reload] = useData<Row>('trading/portfolio/accounts', 15_000);
  const set = (a: Row) => { const amount = window.prompt(`Estimate capital for ${a.account_code} (${a.currency}): the starting equity COREI assumes for this broker account`, a.starting_capital); if (!amount) return;
    const reason = window.prompt('Reason (audit log)'); if (!reason) return;
    void api(`trading/portfolio/accounts/${a.account_id}/capital`, 'PUT', { amount, reason }).then(reload).catch(e => alert((e as Error).message)); };
  return <section className="intel"><Msg error={error} />
    <div className="intel-bar" aria-label="Portfolio workflow">
      <button onClick={() => ctx.open('positions')}>Review positions</button>
      <button onClick={() => ctx.open('allocation')}>Manage allocation</button>
      <button onClick={() => ctx.open('broker')}>Compare broker book</button>
    </div>
    <p className="cfg-note">COREI account estimates can combine paper and broker fills. Broker balances and equity are shown with their source and time in Broker positions.</p>
    <div className="st-cards">{(data?.items ?? []).map((a: Row) => <div key={a.account_id} className="st-card">
      <b>{a.account_code}</b> <small className="cfg-pill">{a.paper ? 'PAPER' : a.currency}</small>{a.paper && <small> {a.currency}</small>}
      <small>COREI equity estimate</small><div className="st-big">{money(a.equity, a.currency)}</div>
      <table className="cfg-table compact"><tbody><tr><td>Starting capital</td><td>{money(a.starting_capital)}{!a.capital_set && <small className="cfg-note"> default</small>}</td></tr>
        <tr><td>Realised</td><td className={Number(a.realised) >= 0 ? 'up' : 'down'}>{money(a.realised)}</td></tr><tr><td>Unrealised</td><td className={Number(a.unrealised) >= 0 ? 'up' : 'down'}>{money(a.unrealised)}</td></tr>
        <tr><td>Realised since UTC midnight + open P&L</td><td className={Number(a.day_pnl) >= 0 ? 'up' : 'down'}>{money(a.day_pnl)}</td></tr><tr><td>Drawdown from peak</td><td>{a.drawdown_pct}%</td></tr></tbody></table>
      {a.missing_fx?.length > 0 && <p className="cfg-error">No FX rate for {a.missing_fx.join(', ')} → {a.currency}: collect that pair (e.g. USDINR).</p>}
      <div className="intel-bar">
        <button onClick={() => openAccountView('positions', a.account_id)}>Positions</button>
        <button onClick={() => openAccountView('broker', a.account_id)}>Broker book</button>
        {a.paper ? <button onClick={() => ctx.open('paper')}>Open paper account</button> : ctx.canRisk && <button onClick={() => set(a)}>Set estimate capital</button>}
      </div></div>)}
      {data && !(data.items ?? []).length && <p className="cfg-note">No account has a deployment or a position yet.</p>}</div>
    <p className="cfg-note">The estimate uses starting capital and COREI’s recorded P&L. A broker deployment’s sizing basis depends on its capital partition and the availability of broker equity.</p></section>;
}

/* 1.48.0 (EX-04): what is left of each entry of a position, with its own stop and target and the fills that closed it.
 * A two-target plan is two entries; the paper worker closes each at its own level. */
function PositionLegs({ account }: { account: string }) {
  const [closed, setClosed] = useState(false);
  const [d, error] = useData<Row>(`trading/portfolio/legs?include_closed=${closed}${account ? `&account_id=${encodeURIComponent(account)}` : ''}`, 15_000, [closed, account]);
  const rows: Row[] = d?.items ?? [];
  const WHY: Record<string, string> = { TAKE_PROFIT: 'take-profit', STOP_LOSS: 'stop-loss', BROKER: 'closed by the broker', CLOSE: 'closed by an order' };
  return <details className="intel-details"><summary>Entries of these positions (legs) · {rows.length}</summary>
    <p className="cfg-note">Each order that opened or added to a position while a stop or target was set is one entry. A reduction goes to the entry its order names; otherwise to the oldest entry first.</p>
    <label className="intel-check"><input type="checkbox" checked={closed} onChange={e => setClosed(e.target.checked)} /> Include closed entries</label>
    <Msg error={error} />
    <div className="cfg-scroll"><table className="cfg-table compact" aria-label="Position entries"><thead><tr><th>Instrument</th><th>Book</th><th>Side</th><th>Opened</th><th>Left</th><th>Entry price</th><th>Stop</th><th>Target</th><th>Order</th><th>Exits</th></tr></thead>
      <tbody>{rows.map((l: Row) => <tr key={l.id}><td>{l.symbol}</td><td>{String(l.mode).toLowerCase()}</td><td>{l.side}</td><td>{num(l.quantity, 2)}</td><td><b>{num(l.remaining, 2)}</b></td><td>{l.entry_price}</td>
        <td>{l.stop_loss ?? '–'}</td><td>{l.take_profit ?? '–'}</td><td><small>{l.client_order_id}</small></td>
        <td><small>{(l.exits ?? []).map((x: Row) => `${num(x.quantity, 2)} at ${x.price} · ${WHY[x.reason] ?? x.reason}${x.linked ? '' : ' (oldest first)'}`).join('; ') || '–'}</small></td></tr>)}
        {d && !rows.length && <tr><td colSpan={10} className="cfg-note">No entries are tracked: positions opened before 1.48.0, or without a stop or target, close whole as before.</td></tr>}</tbody></table></div>
  </details>;
}

function Positions({ ctx }: { ctx: Ctx }) {
  const [closed, setClosed] = useState(false), [data, error, reload] = useData<Row>(`trading/portfolio/positions${closed ? '?include_closed=true' : ''}`, 10_000, [closed]);
  const [accountData, accountError] = useData<Row>('config/accounts', 30_000);
  const accounts: Row[] = accountData?.items ?? [];
  const [account, setAccount] = useAccountView('positions');
  const accountUnavailable = Boolean(account && (accountError || accountData && !accounts.some(a => a.id === account)));
  const [mode, setMode] = useState('');
  const [search, setSearch] = useState('');
  const [selected, setSelected] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [msg, setMsg] = useState(''), [err, setErr] = useState('');
  const rows: Row[] = data?.items ?? [];
  const query = search.trim().toLowerCase();
  const visible = rows.filter(p => !accountUnavailable && (!account || p.account_id === account) && (!mode || p.mode === mode)
    && (!query || `${p.symbol} ${p.strategy_code ?? 'manual'}`.toLowerCase().includes(query)));
  const detail = visible.find(p => p.id === selected);
  const flatten = async (p: Row) => {
    if (pending) return;
    const reason = window.prompt(`Request market closes for all ${p.mode} positions in ${p.account_code} · ${p.symbol}, across deployments and manual trading? Reason:`);
    if (!reason || reason.trim().length < 5) return;
    setPending(true); setErr(''); setMsg('');
    try {
      const result = await api('trading/portfolio/flatten', 'POST', { account_id: p.account_id, instrument_id: p.instrument_id, mode: p.mode, reason, key: key() });
      setMsg(`Close order states · ${result.orders.map((order: Row) => order.state.toLowerCase()).join(', ')}. Review Execution for updates.`);
      reload();
    } catch (error) { setErr((error as Error).message); }
    finally { setPending(false); }
  };
  return <section className="intel">
    <div className="intel-bar">
      <select aria-label="Position account" value={account} onChange={e => { setSelected(null); setAccount(e.target.value); }}>
        <option value="">All accounts</option>{account && !accounts.some(a => a.id === account) && <option value={account}>Linked account</option>}{accounts.map((a: Row) => <option key={a.id} value={a.id}>{a.code} · {a.environment}</option>)}
      </select>
      <select aria-label="Position mode" value={mode} onChange={e => setMode(e.target.value)}>
        <option value="">All modes</option><option value="PAPER">Paper</option><option value="BROKER">Broker</option>
      </select>
      <input type="search" aria-label="Find a position" placeholder="Instrument or strategy" value={search} onChange={e => setSearch(e.target.value)} />
      <label className="intel-check"><input type="checkbox" checked={closed} onChange={e => setClosed(e.target.checked)} /> Include closed</label>
      {data && <small>{visible.length} of {rows.length} positions</small>}
    </div>
    {accountUnavailable && <p role="alert" className="cfg-error">The linked position account is unavailable.</p>}
    {!data && !error && <p role="status">Loading positions…</p>}
    <Msg error={error || err} notice={msg} />
    <div className="cfg-scroll"><table className="cfg-table compact intel-table"><thead><tr><th>Account</th><th>Instrument</th><th>Strategy</th><th>Mode</th><th>Quantity</th><th>Average</th><th>Mark</th><th>Unrealised</th><th>Realised</th><th>Value</th><th>Stop / target</th><th>Opened</th><th /></tr></thead><tbody>
      {visible.map((p: Row) => <tr key={p.id}><td>{p.account_code}</td><td>{p.symbol}</td><td>{p.strategy_code ?? 'manual'}</td><td>{p.mode.toLowerCase()}</td>
        <td className={Number(p.quantity) > 0 ? 'up' : Number(p.quantity) < 0 ? 'down' : ''}><b>{p.quantity}</b></td><td>{p.avg_price ?? '–'}</td><td>{p.mark ?? '–'}</td>
        <td className={Number(p.unrealised_pnl) >= 0 ? 'up' : 'down'}>{p.mark == null && Number(p.quantity) !== 0 ? 'Awaiting mark' : money(p.unrealised_pnl, p.quote_currency)}</td><td>{money(p.realised_pnl, p.quote_currency)}</td><td>{money(p.notional_account, p.account_currency)}</td>
        <td><small>{p.stop_loss ?? '–'} / {p.take_profit ?? '–'}</small></td><td><small>{when(p.opened_at)}</small></td><td><button onClick={() => setSelected(p.id)}>Inspect position</button>{(ctx.canOps || ctx.canRisk) && Number(p.quantity) !== 0 &&
          <button disabled={pending} onClick={() => void flatten(p)}>Flatten {p.mode.toLowerCase()}</button>}</td></tr>)}
      {data && !visible.length && <tr><td colSpan={13} className="cfg-note">No positions match this view.</td></tr>}</tbody></table></div>
    <p className="cfg-note">Flatten requests market closes for the selected account, instrument and mode across deployments and manual trading. A request can be refused or await execution.</p>
    <PositionLegs account={account} />
    {detail && <PositionEvidence key={detail.id} position={detail} close={() => setSelected(null)} />}
  </section>;
}

function PositionEvidence({ position: p, close }: { position: Row; close: () => void }) {
  const [data, error] = useData<Row>(`trading/fills?position_id=${encodeURIComponent(p.id)}&limit=50`, 15_000);
  return <FloatingWindow storageKey="corei.portfolio.position.v1" title={`Position · ${p.symbol} · ${p.account_code}`} onClose={close}
    footer={<div className="cfg-actions">
      {p.mode === 'BROKER' && <><button onClick={() => { close(); openAccountView('broker', p.account_id); }}>Broker book</button>
        <button onClick={() => { close(); openAccountView('breaks', p.account_id); }}>Reconciliation breaks</button></>}
      <button onClick={close}>Close</button>
    </div>}>
    <section className="intel">
      <p><strong>{p.mode}</strong> · {p.strategy_code ?? 'Manual'} · quantity {p.quantity}</p>
      <p>Mark {p.mark ?? 'unavailable'} · {[p.mark_broker_symbol, p.mark_source].filter(Boolean).join(' · ') || 'source unavailable'} · received {when(p.mark_received_at)}</p>
      <p>Conversion {p.quote_currency} → {p.account_currency} · {p.fx_to_account ?? 'FX rate unavailable'}</p>
      {p.mark == null && Number(p.quantity) !== 0 && <p className="cfg-note">Unrealised P&L is unavailable. Displayed exposure can use average cost as an estimate.</p>}
      <h4>Latest 50 fills in this position book</h4>
      <Msg error={error} />
      {!data && !error && <p role="status">Loading fills…</p>}
      {data && <div className="cfg-scroll"><table className="cfg-table compact"><thead><tr><th>Time</th><th>Side</th><th>Quantity</th><th>Price</th><th>Realised</th><th /></tr></thead><tbody>
        {(data.items ?? []).map((fill: Row) => <tr key={fill.id}><td>{when(fill.at)}</td><td>{fill.side}</td><td>{fill.quantity}</td><td>{fill.price}</td>
          <td>{money(fill.realised_pnl, fill.currency)}</td><td>{fill.order_id && <button onClick={() => { close(); openOrder(fill.order_id); }}>Inspect order</button>}</td></tr>)}
        {!data.items?.length && <tr><td colSpan={6}>No fills are recorded for this book.</td></tr>}
      </tbody></table></div>}
    </section>
  </FloatingWindow>;
}

export function PortfolioView() {
  const sections: Section[] = [
    { id: 'accounts', label: 'Accounts', group: 'Overview', hint: 'Equity, P&L today and drawdown per account.', render: ctx => <Accounts ctx={ctx} /> },
    { id: 'paper', label: 'Paper accounts', group: 'Overview', hint: 'Simulated accounts, each with its own currency, amount, markets and costs. Open one to see balance, equity, positions, orders, history, performance and to place paper orders. Nothing reaches a broker.',
      render: ctx => <PaperAccounts canEdit={ctx.canOps} /> },
    { id: 'positions', label: 'Positions', group: 'Work', hint: 'Inspect a position’s valuation and fills, or request closes by execution mode.', render: ctx => <Positions ctx={ctx} /> },
    { id: 'allocation', label: 'Allocation', group: 'Work', hint: 'Capital partitions per account, deployment weights, and rebalancing.', render: ctx => <Allocation ctx={ctx} /> },
    { id: 'copy', label: 'Copy trading', group: 'Work', hint: 'Follower accounts that mirror a master account\'s fills, each with its own size and risk.', render: ctx => <CopyTrading ctx={ctx} /> },
    { id: 'attribution', label: 'Performance', group: 'Monitor', hint: 'P&L, win rate and profit factor per strategy, instrument and account.', render: () => <Performance /> },
    { id: 'contribution', label: 'Attribution', group: 'Monitor', hint: 'Where the result came from: by strategy, deployment, instrument, account, order source.', render: () => <Attribution /> },
    { id: 'exposure', label: 'Exposure', group: 'Monitor', hint: 'Net and gross value per account and instrument.', render: () => <Exposure /> },
    { id: 'broker', label: 'Broker positions', group: 'Monitor', hint: 'What the broker itself holds for a real account.', render: ctx => <BrokerBook ctx={ctx} /> },
    { id: 'capital', label: 'Estimate capital', group: 'Configure', hint: 'Starting equity COREI assumes for a broker account that has no amount of its own (used only for COREI’s equity estimate; paper accounts have their own amount).',
      render: ctx => <SettingsForm canEdit={ctx.canRisk} fields={['default_capital']} intro="A broker account's own estimate capital is set on its card (Overview › Accounts). Paper accounts: Overview › Paper accounts › Funds." /> },
    { id: 'formulas', label: 'Calculations & formulas', group: 'Configure', hint: 'Average cost, realised and unrealised P&L, equity, drawdown, partitions, allocation, copy size and attribution.', render: () => <Formulas stage="Portfolio" /> },
    { id: 'graphs', label: 'Calculation graphs', group: 'Configure', hint: 'Draft and test portfolio graphs. The portfolio engine uses its built-in calculations.', render: ctx => <GraphWorkbench ctx={ctx} purposes={['ALLOCATION', 'MEASURE']} /> },
  ];
  return <StageShell view="Portfolio" sections={sections} defaultSection="accounts" />;
}

/* ---------- Stage 7 · Orders ---------- */

function OrderTable({ rows, open }: { rows: Row[]; open: (r: Row) => void }) {
  return <div className="cfg-scroll"><table className="cfg-table compact intel-table"><thead><tr><th>Time</th><th>Source</th><th>Account</th><th>Instrument</th><th>Side</th><th>Quantity</th><th>Type</th><th>State</th><th>Filled</th><th>Average</th><th>Why</th></tr></thead><tbody>
    {rows.map(o => <tr key={o.id} className="clickable" onClick={() => open(o)}><td><small>{when(o.created_at)}</small></td><td>{o.strategy_code ?? o.source.toLowerCase()} <small className="cfg-note">{o.mode.toLowerCase()}</small></td>
      <td>{o.account_code}</td><td><button className="link" onClick={event => { event.stopPropagation(); open(o); }}>{o.symbol}</button></td><td><b className={o.side === 'BUY' ? 'up' : 'down'}>{o.side}</b></td><td>{o.quantity}</td><td>{o.order_type.toLowerCase()}{o.limit_price ? ` ${o.limit_price}` : ''}</td>
      <td>{statePill(o.state)}</td><td>{o.filled_qty}</td><td>{o.avg_fill_price ?? '–'}</td><td><small>{(o.reasons ?? [])[0] ?? ''}</small></td></tr>)}
    {!rows.length && <tr><td colSpan={11} className="cfg-note">No orders.</td></tr>}</tbody></table></div>;
}

function OrderDetail({ id, close, ctx }: { id: string; close: () => void; ctx: Ctx }) {
  const [o, error, reload] = useData<Row>(`trading/orders/${encodeURIComponent(id)}`, 10_000, [id]);
  const [err, setErr] = useState(''), [res, setRes] = useState<Row | null>(null), [amend, setAmend] = useState<Row | null>(null), [amending,setAmending]=useState(false);
  if (error || !o) return <FloatingWindow storageKey="corei.order.v1" title="Linked order" onClose={close}>
    {error ? <p role="alert" className="cfg-error">The linked order is unavailable for your current session.</p>
      : <p role="status">Loading linked order…</p>}
  </FloatingWindow>;
  const upstox = o.mode === 'BROKER' && o.adapter === 'UPSTOX';
  const working = ['ACKNOWLEDGED', 'PARTIALLY_FILLED'].includes(o.state);
  const sendAmend = async (e: FormEvent) => { e.preventDefault(); if(amending)return; setErr(''); setAmending(true);
    const body: Row = { reason: amend!.reason };
    for (const k of ['limit_price', 'stop_price', 'stop_loss', 'take_profit', 'quantity']) if (String(amend![k] ?? '').trim() !== '') body[k] = String(amend![k]).trim();
    try { await api(`trading/orders/${id}/modify`, 'POST', body); setAmend(null); reload(); } catch (x) { setErr((x as Error).message); } finally {setAmending(false);} };
  const cancel = () => { const reason = window.prompt('Reason for cancelling'); if (reason) void api(`trading/orders/${id}/cancel`, 'POST', { reason }).then(reload).catch(e => setErr((e as Error).message)); };
  return <FloatingWindow storageKey="corei.order.v1" title={`Order · ${o.symbol} ${o.side} ${o.quantity}`} subtitle={o.client_order_id} onClose={close}
    footer={<div className="cfg-actions">{(['ACKNOWLEDGED', 'PARTIALLY_FILLED'].includes(o.state) || (o.state === 'SUBMITTED' && o.mode === 'PAPER') || (o.state === 'APPROVED' && o.mode === 'BROKER')) && ctx.may('POST', '/api/trading/orders/{order_id}/cancel', ctx.canOps || ctx.canRisk) && <button onClick={cancel}>Cancel order</button>}
      {working && (!upstox || ['LIMIT','STOP'].includes(o.order_type)) && ctx.may('POST', '/api/trading/orders/{order_id}/modify', ctx.canOps || ctx.canRisk) && !amend && <button onClick={() => setAmend({ limit_price: o.limit_price ?? '', stop_price: o.stop_price ?? '', stop_loss: upstox?'':o.stop_loss ?? '', take_profit: upstox?'':o.take_profit ?? '', quantity: '', reason: '' })}>Amend</button>}
      {o.hold_for_approval && o.state === 'APPROVED' && ctx.may('POST', '/api/trading/orders/{order_id}/release', ctx.canRisk) && <button className="primary" onClick={() => { const reason = window.prompt('Release this LIVE order to the broker? Reason:'); if (reason) void api(`trading/orders/${id}/release`, 'POST', { reason }).then(reload).catch(e => setErr((e as Error).message)); }}>Release to broker</button>}
      {o.mode === 'BROKER' && o.broker_tag && !['FILLED', 'REJECTED', 'CANCELLED', 'EXPIRED', 'APPROVED'].includes(o.state) && ctx.may('POST', '/api/trading/orders/{order_id}/check-broker', ctx.canOps || ctx.canRisk) && <button onClick={() => void api(`trading/orders/${id}/check-broker`, 'POST').then(reload).catch(e => setErr((e as Error).message))}>Look up at the broker</button>}
      {o.state === 'UNKNOWN' && ctx.may('POST', '/api/trading/orders/{order_id}/resolve', ctx.canRisk) && <button onClick={() => setRes({ outcome: 'FILLED', price: '', quantity: '', reason: '', evidence: 'BROKER_TERMINAL' })}>Resolve</button>}
      {o.state === 'REPLACE_PENDING' && ctx.may('POST', '/api/trading/orders/{order_id}/resolve-replace', ctx.canRisk) && <button onClick={() => setRes({ outcome: 'APPLIED', replace: true, reason: '', evidence: 'BROKER_TERMINAL' })}>Resolve amendment</button>}<button onClick={close}>Close</button></div>}>
    <div className="cfg-form">
      <p>{statePill(o.state)} · {o.mode === 'BROKER' ? 'real' : 'paper'} · {o.order_type.toLowerCase()}{o.limit_price ? ` ${o.limit_price}` : ''}{o.stop_price ? ` stop ${o.stop_price}` : ''} {o.time_in_force} · filled {o.filled_qty}{o.avg_fill_price ? ` at ${o.avg_fill_price}` : ''}
        {o.hold_for_approval && <> · {pill('waiting for a second person', 'warn')}</>}</p>
      {o.state === 'REPLACE_PENDING' && o.pending_replace && <p className="cfg-note">Amendment waiting for the broker: {Object.entries(o.pending_replace.changes ?? {}).map(([k, v]) => `${k.replace('_', ' ')} → ${v ?? 'removed'}`).join(', ')}.
        The order keeps its current terms until the broker confirms; it cannot be amended or cancelled again until then.</p>}
      {o.mode === 'BROKER' && <p className="cfg-note">Adapter {o.adapter ?? '–'} · broker tag <code>{o.broker_tag ?? '–'}</code>{o.broker_order_id ? <> · broker order {o.broker_order_id}</> : null}
        {o.submitted_at && <> · sent {when(o.submitted_at)}</>}{o.checks ? <> · {o.checks} look-ups, last {ago(o.last_check_at)}</> : null}
        {o.stop_loss || o.take_profit ? <> · SL {o.stop_loss ?? '–'} / TP {o.take_profit ?? '–'}</> : null}{o.released_by && <> · released by {o.released_by}</>}</p>}
      {upstox && <p className="cfg-note">Upstox V3 · {o.time_in_force === 'IOC' ? 'IOC' : 'DAY'} at the broker{o.order_type !== 'LIMIT' ? ' · automatic market protection' : ''}</p>}
      {o.routing && <p className="cfg-note">Routed ({o.routing.rule?.toLowerCase().replace('_', ' ')}): {o.routing.because}</p>}
      {o.mode === 'PAPER' && (o.stop_loss || o.take_profit) && <p className="cfg-note">Paper protection · stop-loss {o.stop_loss ?? '–'} · take-profit {o.take_profit ?? '–'}</p>}
      {o.ticket_origin && <details>
        <summary>{o.ticket_origin.kind === 'EI_EVALUATION' ? 'Execution Intelligence evaluation' : 'Research scan result'}</summary>
        <p>{when(o.ticket_origin.bar_time ?? o.ticket_origin.result?.bar_time)} · {o.ticket_origin.symbol ?? o.ticket_origin.instrument}
          {' · '}{o.ticket_origin.decision ?? o.ticket_origin.result?.status}{o.ticket_origin.strategy && ` · ${o.ticket_origin.strategy}`}</p>
        <p>Reference <code>{o.ticket_origin.evaluation_id ?? o.ticket_origin.run_id}</code></p>
        <p>Original plan · entry {o.ticket_origin.plan?.entry ?? o.ticket_origin.result?.entry ?? '–'} · stop-loss
          {' '}{o.ticket_origin.plan?.stop ?? o.ticket_origin.result?.stop_loss ?? '–'} · take-profit {o.ticket_origin.plan?.target1 ?? o.ticket_origin.result?.take_profit ?? '–'}</p>
        {o.submitted_terms && <p>Submitted by {o.created_by} · {o.submitted_terms.side} {o.submitted_terms.quantity} {o.submitted_terms.order_type}
          {' · '}price {o.submitted_terms.limit_price ?? o.submitted_terms.stop_price ?? 'market'} · stop-loss {o.submitted_terms.stop_loss ?? '–'}
          {' · '}take-profit {o.submitted_terms.take_profit ?? '–'}</p>}
      </details>}
      {o.decision_quote && <p className="cfg-note">Decision quote · {o.decision_quote.broker_symbol} · bid {o.decision_quote.bid} / ask {o.decision_quote.ask} · {when(o.decision_quote.received_at)}</p>}
      {o.reasons?.length > 0 && <><b>Refused because</b><Reasons list={o.reasons} /></>}
      <h4>What happened</h4>
      <ol className="st-timeline">{o.events.map((e: Row) => <li key={e.id}><b>{e.state_to.toLowerCase().replace(/_/g, ' ')}</b> <small className="cfg-note">{when(e.at)} · {e.actor}</small>
        {e.detail?.price && <small> · price {e.detail.price}{e.detail.slippage ? ` (slippage ${e.detail.slippage})` : ''}</small>}{e.detail?.reason && <small> · {e.detail.reason}</small>}{e.detail?.reasons && <small> · {e.detail.reasons.join('; ')}</small>}
        {e.detail?.modified && <small> · amended {Object.entries(e.detail.modified).map(([k, v]: [string, any]) => `${k.replace('_', ' ')} ${v[0] ?? '–'} → ${v[1] ?? '–'}`).join(', ')}</small>}
        {e.detail?.match_blocked && <small> · paper match waiting · {e.detail.match_blocked.join(', ')}</small>}
        {e.detail?.deal && <small> · deal {e.detail.deal}</small>}{e.detail?.found && <small> · {e.detail.found}</small>}{e.detail?.replace_requested && <small> · amendment asked: {Object.entries(e.detail.replace_requested).map(([k, v]) => `${k.replace('_', ' ')} → ${v ?? 'removed'}`).join(', ')}</small>}{typeof e.detail?.replace === 'string' && <small> · amendment {e.detail.replace.toLowerCase().replace('_', ' ')}</small>}{e.detail?.not_sent && <small> · not sent</small>}</li>)}</ol>
      {o.risk && <><h4>Risk check</h4><p className="cfg-note">{o.risk.approved ? 'Approved' : 'Refused'} · position {o.risk.inputs?.position_before} → {o.risk.inputs?.position_after}
        {o.risk.inputs?.limits && Object.keys(o.risk.inputs.limits).length ? ` · ${Object.keys(o.risk.inputs.limits).length} applicable limits` : ''}</p>
        <button onClick={() => openOrderRisk(id)}>Inspect risk checks</button></>}
      {o.fills.length > 0 && <><h4>Fills</h4><table className="cfg-table compact"><tbody>{o.fills.map((f: Row) => <tr key={f.id}><td>{f.quantity} at {f.price}</td><td><small>bid {f.quote_bid ?? '–'} / ask {f.quote_ask ?? '–'}</small></td><td><small>realised {f.realised_pnl} {f.currency}</small></td><td><small>{f.broker_deal_id ? `deal ${f.broker_deal_id}` : ''}{f.latency_ms != null ? ` · ${f.latency_ms} ms` : ''}</small></td></tr>)}</tbody></table></>}
      {amend && <form className="intel-edit" onSubmit={sendAmend} aria-label="Amend order">
        <p className="cfg-note">{upstox?'Update the working limit or trigger price at Upstox. The order shows “replace pending” until Upstox accepts; the new terms apply only then.':o.mode==='PAPER'?'New prices pass the pre-trade checks and apply at once.':'New prices pass the pre-trade checks. The order shows “replace pending” until the broker accepts; the new terms apply only then.'}</p>
        <div className="cfg-pair">{o.order_type === 'LIMIT' && <Field label="Limit price"><input aria-label="Amend limit price" inputMode="decimal" value={amend.limit_price} onChange={e => setAmend({ ...amend, limit_price: e.target.value })} /></Field>}
          {o.order_type === 'STOP' && <Field label="Stop price"><input aria-label="Amend stop price" inputMode="decimal" value={amend.stop_price} onChange={e => setAmend({ ...amend, stop_price: e.target.value })} /></Field>}
          {o.mode === 'PAPER' && <Field label="Smaller quantity" hint={`Above ${o.filled_qty} filled, below ${o.quantity}`}><input aria-label="Amend quantity" inputMode="decimal" value={amend.quantity} onChange={e => setAmend({ ...amend, quantity: e.target.value })} /></Field>}</div>
        {!upstox&&<div className="cfg-pair"><Field label="Stop-loss (0 removes)"><input aria-label="Amend stop loss" inputMode="decimal" value={amend.stop_loss} onChange={e => setAmend({ ...amend, stop_loss: e.target.value })} /></Field>
          <Field label="Take-profit (0 removes)"><input aria-label="Amend take profit" inputMode="decimal" value={amend.take_profit} onChange={e => setAmend({ ...amend, take_profit: e.target.value })} /></Field></div>}
        <Field label="Reason (audit log)"><input aria-label="Amend reason" value={amend.reason} onChange={e => setAmend({ ...amend, reason: e.target.value })} /></Field>
        <div className="cfg-actions"><button className="primary" disabled={amending||amend.reason.trim().length < 5}>{amending?'Amending…':'Amend order'}</button><button type="button" disabled={amending} onClick={() => setAmend(null)}>Cancel</button></div></form>}
      {res?.replace && <form className="intel-edit" aria-label="Resolve amendment" onSubmit={e => { e.preventDefault(); void api(`trading/orders/${id}/resolve-replace`, 'POST', { outcome: res.outcome, reason: res.reason, ...evidenceBody(res) })
        .then(() => { setRes(null); reload(); }).catch(x => setErr((x as Error).message)); }}>
        <p className="cfg-note">Use "Look up at the broker" first. Then state what the broker's order shows now.</p>
        <Field label="At the broker"><Choice label="Amendment outcome" value={res.outcome} options={[['APPLIED', 'The new terms are working'], ['NOT_APPLIED', 'The old terms are still working']]} onChange={v => setRes({ ...res, outcome: v })} /></Field>
        <EvidenceFields value={res} onChange={setRes} prefix="Resolve amendment" />
        <Field label="Reason"><input aria-label="Resolve amendment reason" required minLength={5} value={res.reason} onChange={e => setRes({ ...res, reason: e.target.value })} /></Field>
        <div className="cfg-actions"><button className="primary" disabled={!evidenceReady(res)}>Record</button></div></form>}
      {res && !res.replace && <form className="intel-edit" onSubmit={e => { e.preventDefault(); void api(`trading/orders/${id}/resolve`, 'POST', { outcome: res.outcome, reason: res.reason, price: res.price || null, quantity: res.quantity || null,
        broker_deal_id: res.broker_deal_id || null, ...evidenceBody(res) })
        .then(() => { setRes(null); reload(); }).catch(x => setErr((x as Error).message)); }}>
        <p className="cfg-note">Use "Look up at the broker" first; resolve by hand only when the broker shows nothing. COREI never sends an order with an unknown outcome again. If the broker reports a fill later, it is booked on this same order and you are alerted.</p>
        <Field label="Outcome"><Choice label="Resolve outcome" value={res.outcome} options={[['FILLED', 'Filled at the broker'], ['NOT_FILLED', 'Not filled']]} onChange={v => setRes({ ...res, outcome: v })} /></Field>
        {res.outcome === 'FILLED' && <div className="cfg-pair"><Field label="Price"><input aria-label="Resolve price" value={res.price} onChange={e => setRes({ ...res, price: e.target.value })} /></Field>
          <Field label="Quantity (blank = the rest)"><input aria-label="Resolve quantity" value={res.quantity} onChange={e => setRes({ ...res, quantity: e.target.value })} /></Field></div>}
        <EvidenceFields value={res} onChange={setRes} prefix="Resolve" deal={res.outcome === 'FILLED'} />
        <Field label="Reason"><input aria-label="Resolve reason" required minLength={5} value={res.reason} onChange={e => setRes({ ...res, reason: e.target.value })} /></Field>
        <div className="cfg-actions"><button className="primary" disabled={!evidenceReady(res, res.outcome === 'FILLED')}>Record</button></div></form>}
      <Msg error={err} />
    </div>
  </FloatingWindow>;
}

function Blotter({ ctx, openOnly = false }: { ctx: Ctx; openOnly?: boolean }) {
  const [state, setState] = useState(''), [data, error] = useData<Row>(`trading/orders?limit=500${state ? `&state=${state}` : ''}${openOnly ? '&open_only=true' : ''}`, 10_000, [state]);
  const section = openOnly ? 'today' : 'orders';
  const id = useOrderFocus(section);
  const [search, setSearch] = useState('');
  const query = search.trim().toLowerCase();
  const rows: Row[] = (data?.items ?? []).filter((row: Row) => !query
    || [row.account_code, row.symbol, row.strategy_code, row.client_order_id, row.broker_order_id].some(value => String(value ?? '').toLowerCase().includes(query)));
  return <section className="intel">
    {!openOnly && <div className="intel-bar"><select aria-label="Order state" value={state} onChange={e => setState(e.target.value)}><option value="">All states</option>
      {['APPROVED', 'SUBMITTED', 'ACKNOWLEDGED', 'PARTIALLY_FILLED', 'CANCEL_PENDING', 'REPLACE_PENDING', 'FILLED', 'REJECTED', 'CANCELLED', 'EXPIRED', 'UNKNOWN'].map(s => <option key={s}>{s}</option>)}</select>
      <input type="search" aria-label="Find an order" placeholder="Account, symbol, strategy or order ID" value={search} onChange={event => setSearch(event.target.value)} />
      {data && <small>{rows.length} shown · latest 500 matching state</small>}</div>}
    <Msg error={error} />
    {!data && !error && <p role="status">Loading orders…</p>}
    {data && <OrderTable rows={rows} open={o => openOrder(o.id, section)} />}
    {id && <OrderDetail key={id} id={id} close={() => clearOrderFocus(section)} ctx={ctx} />}
  </section>;
}

const blankTicket = { mode: 'PAPER', account_id: '', route: 'NONE', route_accounts: [] as string[], instrument_id: '', side: 'BUY', quantity: '', order_type: 'MARKET', limit_price: '', stop_price: '',
  stop_loss: '', take_profit: '', time_in_force: 'GTC', reason: '' };

function Ticket({ ctx }: { ctx: Ctx }) {
  const { accounts, instruments, ticketListsReady } = Lists();
  const [f, setF] = useState<Row>(blankTicket);
  const [k, setK] = useState(key()), [out, setOut] = useState<Row | null>(null), [err, setErr] = useState(''), [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false), linked = useRef<string | null>(null);
  const visible = useViewVisible();
  useEffect(() => {
    if (!visible) return;
    const loadScope = () => {
      const scope = takeTicketScope();
      const scopeId = scope ? `${scope.account_id}/${scope.instrument_id}/${scope.mode}` : null;
      if (scopeId === linked.current && !scope?.ticket_key) return;
      linked.current = scopeId;
      const { ticket_key, ...fields } = scope ?? {};
      setF({ ...blankTicket, ...fields });
      setK(ticket_key ?? key()); setOut(null); setErr(''); setConfirm(false);
    };
    loadScope();
    return watchTicketScope(loadScope);
  }, [visible]);
  useEffect(() => {   // 1.26.0 (CR-36): keep the draft (and its idempotency key) across a refresh of this tab
    if (out || !f.account_id || !f.instrument_id || (f.mode !== 'PAPER' && f.mode !== 'BROKER')) return;
    saveTicketDraft({ ...f, ticket_key: k } as never);
  }, [f, k, out]);
  const acct = accounts.find((a: Row) => a.id === f.account_id);
  const validInstrument = instruments.some((i: Row) => i.id === f.instrument_id);
  const validAccounts = f.route === 'NONE' ? !!acct : f.route_accounts.length > 0 && f.route_accounts.every((id: string) => accounts.some((a: Row) => a.id === id));
  const unavailable = ticketListsReady && ((!!f.instrument_id && !validInstrument) || (f.route === 'NONE' && !!f.account_id && !acct));
  const real = f.mode === 'BROKER', live = real && (f.route === 'NONE' ? acct?.environment === 'LIVE' : accounts.some((a: Row) => f.route_accounts.includes(a.id) && a.environment === 'LIVE'));
  const send = async (e: FormEvent) => { e.preventDefault(); setErr('');
    if (busy || !validInstrument || !validAccounts) return;
    if (real && !confirm) { setConfirm(true); return; }
    setConfirm(false);
    setBusy(true);
    try { const o = await api('trading/orders', 'POST', { ...f, account_id: f.route === 'NONE' ? f.account_id : null, route_accounts: f.route === 'NONE' ? [] : f.route_accounts,
      limit_price: f.order_type === 'LIMIT' ? f.limit_price : null, stop_price: f.order_type === 'STOP' ? f.stop_price : null, stop_loss: f.stop_loss || null, take_profit: f.take_profit || null, ticket_key: k });
      setOut(o); saveTicketDraft(null); } catch (x) { setErr((x as Error).message); } finally { setBusy(false); } };
  if (!ctx.canOps) return <p className="cfg-note">Trading operations place orders.</p>;
  const newTicket = () => { setK(key()); setOut(null); setErr(''); setConfirm(false); };
  const set = (patch: Row) => { setF({ ...f, ...patch }); setConfirm(false); if (out) newTicket(); };
  return <section className="intel">
    <form className="cfg-form" onSubmit={send}>
      {unavailable && <p role="alert" className="cfg-error">The linked account or instrument is unavailable for your current session. Choose from the available options.</p>}
      <Field label="Order"><Choice label="Ticket mode" value={f.mode} options={[['PAPER', 'Paper (COREI fills it)'], ['BROKER', 'Real (sent to the broker)']]} onChange={v => set({ mode: v })} /></Field>
      {real && <p className={live ? 'cfg-error' : 'cfg-note'}>{live ? 'LIVE account: real money. ' : 'Real order on a demo account. '}Sent through the account's broker connection after the risk check, only when order sending is on for its environment
        {live ? '; manual LIVE orders wait for a second person (four-eyes) unless switched off in Execution settings' : ''}.</p>}
      <div className="cfg-pair"><Field label="Where"><Choice label="Ticket routing" value={f.route} options={[['NONE', 'One account'], ['BEST_PRICE', 'Best price'], ['LOWEST_COST', 'Lowest cost'], ['PRIORITY', 'First that can'], ['SPLIT_EQUAL', 'Split equally']]} onChange={v => set({ route: v })} /></Field>
        {f.route === 'NONE' ? <Field label="Account"><select aria-label="Ticket account" required value={f.account_id} onChange={e => set({ account_id: e.target.value })}><option value="">Choose…</option>
          {accounts.map((a: Row) => <option key={a.id} value={a.id}>{a.code} · {a.environment}</option>)}</select></Field>
          : <Field label="Accounts it may use"><div className="intel-checks">{accounts.map((a: Row) => <label key={a.id} className="intel-check"><input type="checkbox" checked={f.route_accounts.includes(a.id)}
            onChange={e => set({ route_accounts: e.target.checked ? [...f.route_accounts, a.id] : f.route_accounts.filter((x: string) => x !== a.id) })} /> {a.code}</label>)}</div></Field>}
        <Field label="Instrument"><select aria-label="Ticket instrument" required value={f.instrument_id} onChange={e => set({ instrument_id: e.target.value })}><option value="">Choose…</option>
          {instruments.map((i: Row) => <option key={i.id} value={i.id}>{i.symbol} · {i.name}</option>)}</select></Field></div>
      <div className="cfg-pair"><Field label="Side"><Choice label="Ticket side" value={f.side} options={[['BUY', 'Buy'], ['SELL', 'Sell']]} onChange={v => set({ side: v })} /></Field>
        <Field label="Quantity (lots / contracts)"><input aria-label="Ticket quantity" required inputMode="decimal" value={f.quantity} onChange={e => set({ quantity: e.target.value })} /></Field></div>
      <div className="cfg-pair"><Field label="Type"><Choice label="Ticket type" value={f.order_type} options={[['MARKET', 'Market'], ['LIMIT', 'Limit'], ['STOP', 'Stop']]} onChange={v => set({ order_type: v })} /></Field>
        {f.order_type === 'LIMIT' && <Field label="Limit price"><input aria-label="Ticket limit" required inputMode="decimal" value={f.limit_price} onChange={e => set({ limit_price: e.target.value })} /></Field>}
        {f.order_type === 'STOP' && <Field label="Stop price"><input aria-label="Ticket stop" required inputMode="decimal" value={f.stop_price} onChange={e => set({ stop_price: e.target.value })} /></Field>}
        <Field label="Time in force"><Choice label="Ticket TIF" value={f.time_in_force} options={[['GTC', 'Until cancelled'], ['DAY', 'Today (market close)'], ['IOC', 'Immediate or cancel']]} onChange={v => set({ time_in_force: v })} /></Field></div>
      <div className="cfg-pair"><Field label="Stop-loss" hint={real ? 'Optional. MT5 attaches it to the position.' : 'Optional. Applies when the order opens or reverses the paper position.'}><input aria-label="Ticket stop loss" inputMode="decimal" value={f.stop_loss} onChange={e => set({ stop_loss: e.target.value })} /></Field>
        <Field label="Take-profit"><input aria-label="Ticket take profit" inputMode="decimal" value={f.take_profit} onChange={e => set({ take_profit: e.target.value })} /></Field></div>
      <Field label="Reason (audit log)"><input aria-label="Ticket reason" value={f.reason} onChange={e => set({ reason: e.target.value })} /></Field>
      {confirm && <p className="cfg-error" role="alert">Send {f.side} {f.quantity} {instruments.find((i: Row) => i.id === f.instrument_id)?.symbol ?? ''} {f.order_type.toLowerCase()} to the broker{f.route === 'NONE' ? ` on ${acct?.code ?? ''}` : ` (${f.route.toLowerCase().replace('_', ' ')})`}? Press again to confirm.</p>}
      <div className="cfg-actions"><button className={real ? 'danger' : 'primary'} disabled={busy || !validInstrument || !validAccounts}>{busy ? 'Sending…' : real ? (confirm ? 'Confirm: send the real order' : 'Place real order') : 'Place paper order'}</button>
        {(out || err) && <button type="button" disabled={busy} onClick={newTicket}>Start a new ticket</button>}</div>
    </form>
    <Msg error={err} />
    {out && <div className="intel-edit">
      {out.route_progress && <p role="status">Split at submission · requested {out.route_progress.requested_quantity} · routed {out.route_progress.routed_quantity}
        {' · '}filled {out.route_progress.filled_quantity} · working {out.route_progress.working_quantity} · uncertain {out.route_progress.uncertain_quantity}
        {' · '}unrouted {out.route_progress.unrouted_quantity} · closed unfilled {out.route_progress.closed_unfilled_quantity}
        {Number(out.route_progress.overfilled_quantity) > 0 && ` · excess fills ${out.route_progress.overfilled_quantity}`}</p>}
      {(out.legs ?? [out]).map((o: Row) => <p key={o.id}><b>{o.duplicate ? 'Already placed (same ticket): ' : ''}{o.side} {o.quantity}</b> → {statePill(o.state)}{o.avg_fill_price ? ` at ${o.avg_fill_price}` : ''}
      {o.hold_for_approval ? <> · {pill('waiting for a second person', 'warn')}</> : null}{o.routing ? <small className="cfg-note"> · {o.routing.because}</small> : null}
      {o.id && <button className="link" onClick={() => openOrder(o.id)}>Inspect order</button>}</p>)}<Reasons list={out.reasons} /></div>}
  </section>;
}

function Fills() {
  const [data, error] = useData<Row>('trading/fills', 15_000);
  return <section className="intel"><Msg error={error} />
    <table className="cfg-table compact intel-table"><thead><tr><th>Time</th><th>Source</th><th>Account</th><th>Instrument</th><th>Side</th><th>Quantity</th><th>Price</th><th>Bid / ask</th><th>Slippage</th><th>Latency</th><th>Realised</th><th /></tr></thead><tbody>
      {(data?.items ?? []).map((f: Row) => <tr key={f.id}><td><small>{when(f.at)}</small></td><td>{f.strategy_code ?? 'manual'} <small className="cfg-note">{f.mode.toLowerCase()}</small></td><td>{f.account_code}</td><td>{f.symbol}</td><td>{f.side}</td>
        <td>{f.quantity}</td><td>{f.price}</td><td><small>{f.quote_bid ?? '–'} / {f.quote_ask ?? '–'}</small></td><td>{f.slippage ?? '–'}</td><td>{f.latency_ms != null ? `${f.latency_ms} ms` : '–'}</td><td className={Number(f.realised_pnl) >= 0 ? 'up' : 'down'}>{f.realised_pnl} {f.currency}</td><td>{f.order_id && <button onClick={() => openOrder(f.order_id)}>Inspect order</button>}</td></tr>)}
      {data && !(data.items ?? []).length && <tr><td colSpan={12} className="cfg-note">No fills yet.</td></tr>}</tbody></table></section>;
}

function OrdersOverview({ ctx }: { ctx: Ctx }) {
  const [ov, error] = useData<Row>('trading/overview', 10_000);
  const [status, statusError] = useData<Row>('trading/execution/status', 10_000);
  const o = ov?.orders_today ?? {};
  return <section className="intel">
    <div className="intel-bar" aria-label="Execution workflow">
      <button onClick={() => ctx.open('flow')}>From strategies</button>
      <button onClick={() => ctx.open('queue')}>Review decisions</button>
      <button onClick={() => ctx.open('waiting')}>Review waiting orders{status ? ` (${status.open?.APPROVED ?? 0})` : ''}</button>
      <button onClick={() => ctx.open('unknown')}>Investigate unknown orders{ov?.unknown_orders != null ? ` (${ov.unknown_orders})` : ''}</button>
      <button onClick={() => ctx.open('connections')}>Broker connections</button>
    </div>
    <Msg error={[error, statusError].filter(Boolean).join(' · ')} />
    {!ov && !error && <p role="status">Loading execution summary…</p>}
    {ov && <Kpis items={[['Orders created today (UTC)', Object.values(o).reduce((a: number, b: any) => a + Number(b), 0)],
      ['Filled', o.FILLED ?? 0, 'Current state of orders created today', 'up'], ['Open order records', ov.open_orders],
      ['Rejected', o.REJECTED ?? 0, 'Risk, dispatch or broker refusal', o.REJECTED ? 'warn' : ''],
      ['Outcome unknown', ov.unknown_orders, 'Check with the broker before resolution', ov.unknown_orders ? 'warn' : '']]} />}
    {status && <Kpis items={[['Held for approval', status.held_for_approval ?? 0], ['Approved for dispatch',
      Math.max(0, (status.open?.APPROVED ?? 0) - (status.held_for_approval ?? 0))],
      ['Cancel pending', status.open?.CANCEL_PENDING ?? 0, 'Broker confirmation may still be outstanding'],
      ['Amend pending', status.open?.REPLACE_PENDING ?? 0, 'An amendment waits for the broker’s confirmation', status.open?.REPLACE_PENDING ? 'warn' : ''],
      ['Dispatcher', status.running ? 'Running' : 'Stopped']]}/>}
    <h4>Working orders</h4><Blotter ctx={ctx} openOnly />
    <p className="cfg-note">Every order: new → approved by risk (or refused with reasons) → submitted → acknowledged → filled. A repeat of the same decision or ticket is one order, never two.
      An order whose outcome is not known waits for a check at the broker; it is never sent again.</p>
  </section>;
}

function ExecutionSettings({ ctx }: { ctx: Ctx }) {
  return <section className="intel">
    <SettingsForm canEdit={ctx.canRisk} fields={['paper_slippage_ticks', 'pre_check_orders', 'live_four_eyes', 'broker_timeout_seconds', 'unknown_check_seconds', 'max_deviation_points',
      'broker_magic', 'upstox_product', 'realign_max_attempts', 'recon_interval_minutes', 'recon_qty_tolerance', 'recon_cash_tolerance', 'recon_fee_tolerance_pct', 'recon_confirm_minutes', 'recon_kill_on_break']} />
    <h4>Paper and real</h4>
    <p className="cfg-note">A deployment's mode is set in Strategies › Deployments; a ticket chooses its own. <b>Paper</b>: COREI fills at the live bid/ask plus the slippage above. <b>Real (broker)</b>: demo or live
      accounts — MT5 through the COREI terminal bridge (master password), Upstox through its order API — only when Setup › Order sending is on for that environment. A real order is recorded as
      SUBMITTED before it leaves COREI; with no answer it becomes UNKNOWN and is looked up by its tag, never sent again.</p>
    <button onClick={() => goto('Configuration', 'controls')}>Order sending (Setup)</button>
  </section>;
}

function AlgoDesk({ ctx }: { ctx: Ctx }) {
  const { accounts, instruments } = Lists();
  return <section className="intel"><AlgoBlotter ctx={ctx} /><h4>Start an algorithm</h4><AlgoTicket ctx={ctx} accounts={accounts} instruments={instruments} /></section>;
}

function WithDetail({ ctx, section, body }: { ctx: Ctx; section: 'waiting' | 'unknown'; body: (open: (id: string) => void) => ReactNode }) {
  const id = useOrderFocus(section);
  return <>{body(order => openOrder(order, section))}{id && <OrderDetail key={id} id={id} close={() => clearOrderFocus(section)} ctx={ctx} />}</>;
}

export function OrdersView() {
  const sections: Section[] = [
    { id: 'today', label: 'Dashboard', group: 'Overview', hint: 'Orders today, working orders and anything that needs a person.', render: ctx => <OrdersOverview ctx={ctx} /> },
    { id: 'flow', label: 'From strategies', group: 'Overview', hint: 'Every decision coming from the strategies: signal → decision → risk → order → fill, with what waits for you.', render: ctx => <DecisionFlow ctx={ctx} /> },
    { id: 'queue', label: 'Decision queue', group: 'Work', hint: 'Decisions waiting for a trader: execute (full or smaller, market or limit) or decline — one or all.', render: ctx => <DecisionQueue ctx={ctx} /> },
    { id: 'orders', label: 'Orders', group: 'Work', hint: 'Every order with its full history: open one to see each step, the risk check and the fills.', render: ctx => <Blotter ctx={ctx} /> },
    { id: 'algos', label: 'Execution algorithms', group: 'Work', hint: 'Work an order over time as child orders: TWAP, VWAP, POV or iceberg, with a price cap; progress, average against arrival in bp, pause, resume, cancel.', render: ctx => <AlgoDesk ctx={ctx} /> },
    { id: 'ticket', label: 'Order ticket', group: 'Work', hint: 'Place a paper or real order by hand, on one account or routed; same risk check.', render: ctx => <Ticket ctx={ctx} /> },
    { id: 'waiting', label: 'Waiting', group: 'Work', hint: 'Real orders waiting for a second person (four-eyes) or for the dispatcher.', render: ctx => <WithDetail ctx={ctx} section="waiting" body={open => <Waiting ctx={ctx} open={open} />} /> },
    { id: 'unknown', label: 'Unknown', group: 'Work', hint: 'Orders sent with no answer: looked up at the broker, never sent again.', render: ctx => <WithDetail ctx={ctx} section="unknown" body={open => <Unknown ctx={ctx} open={open} />} /> },
    { id: 'fills', label: 'Fills', group: 'Monitor', hint: 'Every fill with the price at the time, the slippage and the latency.', render: () => <Fills /> },
    { id: 'connections', label: 'Broker connections', group: 'Monitor', hint: 'The dispatcher, order sending, and which accounts can take real orders through what.', render: ctx => <Connections ctx={ctx} /> },
    { id: 'routing', label: 'Routing', group: 'Monitor', hint: 'Compare accounts for one order: price, spread, slippage, eligibility.', render: () => <Routing /> },
    { id: 'policy', label: 'Execution policy', group: 'Configure', hint: 'Per strategy: automatic, trader approves or signal only; market or limit, offset, time in force, approval window.', render: ctx => <ExecutionPolicies ctx={ctx} /> },
    { id: 'execution', label: 'Execution settings', group: 'Configure', hint: 'Paper fills, real orders (pre-check, four-eyes, timeouts, magic number), reconciliation.', render: ctx => <ExecutionSettings ctx={ctx} /> },
    { id: 'formulas', label: 'Calculations & formulas', group: 'Configure', hint: 'Client order ID, paper fill price, slippage, latency, routing scores and the UNKNOWN look-up.', render: () => <Formulas stage="Execution" /> },
    { id: 'graphs', label: 'Calculation graphs', group: 'Configure', hint: 'Execution measures as graphs (slippage, cost, fill quality) on stored bars.', render: ctx => <GraphWorkbench ctx={ctx} purposes={['MEASURE']} /> },
  ];
  return <StageShell view="Execution" sections={sections} defaultSection="today" />;
}


/** 1.18.0 (S-4.8): validate an intelligence on data it never saw, and set the stage it is used at (only as far as the
 *  evidence supports; demotion is always allowed). */
function Validation({ ctx }: { ctx: Ctx }) {
  const [sources] = useData<Row>('trading/sources', 0), [defs] = useData<Row>('trading/signal-library/definitions', 0);
  const [st, stErr, reloadSt] = useData<Row>('trading/intelligence-stages', 30_000);
  const today = new Date(), back = new Date(Date.now() - 90 * 86400_000);
  const [f, setF] = useState<Row>({ intelligence: 'SIGNAL', subject: '', source: '', timeframe: 'H1', from: back.toISOString().slice(0, 10), to: today.toISOString().slice(0, 10), horizon: '5' });
  const [res, setRes] = useState<Row | null>(null), [err, setErr] = useState(''), [busy, setBusy] = useState(false);
  const [stage, setStage] = useState<Row>({ stage: 'ADVISORY', reason: '' }), [msg, setMsg] = useState('');
  const run = async (e: FormEvent) => {
    e.preventDefault(); setErr(''); setBusy(true);
    try {
      const [account_id, broker_symbol] = splitSource(f.source);
      setRes(await api('trading/validations', 'POST', f.intelligence === 'SIGNAL'
        ? { intelligence: 'SIGNAL', subject: f.subject, account_id, broker_symbol, timeframe: f.timeframe, range_from: `${f.from}T00:00:00Z`, range_to: `${f.to}T23:59:59Z`, horizon_bars: Number(f.horizon) }
        : { intelligence: 'OPTIONS', subject: f.subject.trim().toUpperCase(), horizon_bars: Number(f.horizon) }));
      reloadSt();
    } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  };
  const promote = async (e: FormEvent) => {
    e.preventDefault(); setErr(''); setMsg('');
    try { await api('trading/intelligence-stages', 'PUT', { intelligence: res!.intelligence, subject: res!.subject, stage: stage.stage, validation_id: res!.id, reason: stage.reason });
      setMsg(`${res!.subject} is now ${stage.stage.toLowerCase()}.`); reloadSt(); } catch (x) { setErr((x as Error).message); }
  };
  const m = res?.metrics;
  return <section className="intel" aria-label="Validation">
    <form className="cfg-form" onSubmit={run}>
      <div className="cfg-pair"><Field label="Intelligence"><Choice label="Validation intelligence" value={f.intelligence} options={[['SIGNAL', 'Signal library'], ['OPTIONS', 'Options intelligence']]} onChange={v => setF({ ...f, intelligence: v, subject: '' })} /></Field>
        {f.intelligence === 'SIGNAL' ? <Field label="Signal"><select aria-label="Validation signal" required value={f.subject} onChange={e => setF({ ...f, subject: e.target.value })}><option value="">Choose…</option>
          {(defs?.items ?? []).map((d: Row) => <option key={d.code} value={d.code}>{d.code} · {d.label ?? d.kind}</option>)}</select></Field>
          : <Field label="Underlying"><input aria-label="Validation underlying" required value={f.subject} onChange={e => setF({ ...f, subject: e.target.value })} /></Field>}</div>
      {f.intelligence === 'SIGNAL' && <><div className="cfg-pair"><Field label="Data"><select aria-label="Validation source" required value={f.source} onChange={e => setF({ ...f, source: e.target.value })}><option value="">Choose…</option>
          {(sources?.items ?? []).map((s: Row) => <option key={s.account_id + s.broker_symbol} value={`${s.account_id}|${s.broker_symbol}`}>{s.account_code} · {s.broker_symbol}</option>)}</select></Field>
          <Field label="Timeframe"><select aria-label="Validation timeframe" value={f.timeframe} onChange={e => setF({ ...f, timeframe: e.target.value })}>{['M5', 'M15', 'M30', 'H1', 'H4', 'D1'].map(t => <option key={t}>{t}</option>)}</select></Field></div>
        <div className="cfg-pair"><Field label="From"><input aria-label="Validation from" type="date" value={f.from} onChange={e => setF({ ...f, from: e.target.value })} /></Field>
          <Field label="To"><input aria-label="Validation to" type="date" value={f.to} onChange={e => setF({ ...f, to: e.target.value })} /></Field></div></>}
      <Field label={f.intelligence === 'SIGNAL' ? 'Horizon (bars)' : 'Horizon (minutes)'}><input aria-label="Validation horizon" value={f.horizon} onChange={e => setF({ ...f, horizon: e.target.value })} /></Field>
      {(ctx.canOps || ctx.canRisk) && <div className="cfg-actions"><button className="primary" disabled={busy}>{busy ? 'Validating…' : 'Validate'}</button></div>}</form>
    <Msg error={err || stErr} notice={msg} />
    {m && <>
      <Kpis items={[['Evidence supports', m.suggested, 'Shadow · advisory · gating', m.suggested === 'GATING' ? 'up' : m.suggested === 'ADVISORY' ? 'warn' : undefined],
        ['Events', `${m.labelled_events ?? m.events} (${m.purged} purged)`], ['IC (mean)', m.ic_mean ?? '–', 'Rank correlation of the score with the forward return'],
        ['IC t-stat', m.ic_t ?? '–'], ['IR', m.ir ?? '–'], ['Hit rate', m.hit_rate == null ? '–' : `${Math.round(m.hit_rate * 100)}%`],
        ['Brier skill', m.brier_skill ?? '–', 'Above 0: better than always guessing the base rate']]} />
      <div className="cfg-pair"><Table cols={[['Fold', r => r.fold], ['Events', r => r.events], ['IC', r => r.ic ?? '–']]} rows={m.folds} empty="" rowKey={r => String(r.fold)} />
        <Table cols={[['Forecast', r => r.bin], ['Mean forecast', r => r.mean_p ?? '–'], ['Happened', r => r.observed ?? '–'], ['Count', r => r.count]]} rows={m.reliability} empty="" rowKey={r => r.bin} /></div>
      <p className="cfg-note">Data <code>{String(res!.data_hash).slice(0, 12)}</code> · walk-forward in {m.folds.length} folds; labels that cross a fold's end are purged and each later fold starts after an embargo of the horizon. Thresholds: advisory {m.thresholds.advisory_min} events, gating {m.thresholds.gating_min}.</p>
      {ctx.may('PUT', '/api/trading/intelligence-stages', ctx.canRisk) && <form className="cfg-form" onSubmit={promote} aria-label="Set stage"><div className="cfg-pair">
        <Field label="Use at stage"><Choice label="Stage" value={stage.stage} options={[['SHADOW', 'Shadow (recorded only)'], ['ADVISORY', 'Advisory (shown with its reliability)'], ['GATING', 'Gating (may block or size)']]} onChange={v => setStage({ ...stage, stage: v })} /></Field>
        <Field label="Reason (audit log)"><input aria-label="Stage reason" required minLength={5} value={stage.reason} onChange={e => setStage({ ...stage, reason: e.target.value })} /></Field></div>
        <div className="cfg-actions"><button className="primary">Set stage</button></div></form>}</>}
    <h4>Stages</h4>
    <Table cols={[['Intelligence', r => r.intelligence.toLowerCase()], ['Subject', r => r.subject], ['Stage', r => pill(r.stage.toLowerCase(), r.stage === 'GATING' ? 'ok' : r.stage === 'ADVISORY' ? 'warn' : 'off')],
      ['Evidence supports', r => r.evidence_supports?.toLowerCase() ?? '–'], ['Validated', r => r.validated_at ? when(r.validated_at) : '–'], ['Set by', r => `${r.set_by} · ${r.reason}`]]}
      rows={st?.items ?? []} loading={!st} empty="Nothing validated yet." rowKey={r => r.intelligence + r.subject} />
    <p className="cfg-note">On LIVE, a signal-blend strategy needs every signal it uses at Gating. Market-engine and execution intelligence have no validator yet: they stay shadow or advisory.</p></section>;
}

