/* The controls added in 0.45 to Stages 4–7 and the whole of Stage 8, in the same StageShell frame.
 * Why: real execution (demo and live), post-trade and the advanced risk, strategy and portfolio controls need screens
 * that read the same way as the rest: what it is, the numbers, what needs a person, and the action with its reason.
 * Purpose: Risk › VaR and margin, Stress tests; Strategies › Optimise, Drift; Portfolio › Allocation, Copy trading,
 * Attribution, Broker book; Execution › Waiting for approval, Unknown, Connections, Routing; Post-trade (Stage 8):
 * dashboard, breaks, reconciliation runs, broker book, TCA, trade journal, statements, order audit trail, exports.
 * Must never: decide anything itself (the backend decides; these screens show and ask). */
import GraphWorkbench from './calc/GraphWorkbench';
import { Fragment, useState, type FormEvent, type ReactNode } from 'react';
import { api, Choice, Field } from './Configuration';
import { Formulas } from './SignalLibrary';
import { goto, openAccountView, openOrder, useAccountView } from './nav';
import StageShell, { ago, Kpis, money, Msg, num, pill, Reasons, statePill, useData, when, type Ctx, type Row, type Section } from './StageShell';
import { splitSource } from './source';

/** 1.26.0 (CR-39): `loading` (data not yet received) is shown as "Loading…", never as the empty message, so an empty
 * list is only ever said when the server answered with nothing. */
export function Table({ cols, rows, empty, rowKey, loading = false }: { cols: [string, (r: Row) => ReactNode][]; rows: Row[]; empty: string; rowKey?: (r: Row, i: number) => string; loading?: boolean }) {
  return <div className="cfg-scroll"><table className="cfg-table compact intel-table"><thead><tr>{cols.map(([h]) => <th key={h}>{h}</th>)}</tr></thead><tbody>
    {rows.map((r, i) => <tr key={rowKey ? rowKey(r, i) : r.id ?? i}>{cols.map(([h, f]) => <td key={h}>{f(r)}</td>)}</tr>)}
    {!rows.length && <tr><td colSpan={cols.length} className="cfg-note" aria-busy={loading || undefined}>{loading ? 'Loading…' : empty}</td></tr>}</tbody></table></div>;
}
const signed = (v: any, ccy?: string) => <span className={Number(v) >= 0 ? 'up' : 'down'}>{money(v, ccy)}</span>;
const useAccounts = () => { const [a] = useData<Row>('config/accounts', 0); return (a?.items ?? []) as Row[]; };
function AccountPick({ value, change, label = 'Account', all = false }: { value: string; change: (v: string) => void; label?: string; all?: boolean }) {
  const [data, error] = useData<Row>('config/accounts', 30_000);
  const accounts: Row[] = data?.items ?? [];
  const unlisted = value && !accounts.some(a => a.id === value);
  return <><select aria-label={label} value={value} onChange={e => change(e.target.value)}><option value="">{all ? 'All accounts' : 'Choose an account…'}</option>
    {unlisted && <option value={value}>Linked account</option>}
    {accounts.map(a => <option key={a.id} value={a.id}>{a.code} · {a.environment}</option>)}</select>
    {value && (error || data && unlisted) && <span role="alert" className="cfg-error">The linked account is unavailable.</span>}</>;
}
const days = (n: number) => <>{[1, 7, 30, 90, 365].map(d => <option key={d} value={d}>{d === 1 ? 'Today' : `Last ${d} days`}</option>)}{n ? null : null}</>;

/* ---------- Stage 5 · Risk: VaR, margin, stress ---------- */

export function VarMargin({ ctx }: { ctx?: Ctx }) {
  const [data, error] = useData<Row>('trading/risk/var', 60_000);
  const [open, setOpen] = useState<string | null>(null);
  const items: Row[] = data?.items ?? [];
  // One row per account (0.69.2) so 100+ accounts stay readable; click a row for its instruments.
  return <section className="intel"><Msg error={error} />
    {ctx && <div className="intel-bar"><button onClick={() => ctx.open('var-settings')}>VaR settings</button></div>}
    {items.length > 0 && <div className="cfg-scroll"><table className="cfg-table compact intel-table"><thead><tr><th>Account</th><th>Equity</th><th>VaR</th><th>VaR % equity</th>
      <th>Expected shortfall</th><th>Worst bar</th><th>Margin in use</th><th>Broker margin</th></tr></thead><tbody>
      {items.map((v: Row) => <Fragment key={v.account_id}><tr className="rl-click" onClick={() => setOpen(open === v.account_id ? null : v.account_id)}>
        <td><b>{v.account_code}</b> <small className="cfg-note">{open === v.account_id ? '▾' : '▸'}</small></td><td>{money(v.equity, v.currency)}</td>
        {v.error ? <td colSpan={6} className="cfg-error">VaR not available: {v.error}</td> : <>
          <td title={`Loss not exceeded on ${v.confidence}% of the ${v.bars} past ${v.timeframe} bars`}>{money(v.var, v.currency)} <small className="cfg-note">{v.confidence}% · 1 {v.timeframe}</small></td>
          <td>{v.var_pct ?? '–'}%</td><td>{money(v.es, v.currency)}</td><td>{money(v.worst, v.currency)}</td>
          <td title={`Position value ÷ leverage ${v.margin?.leverage}`}>{money(v.margin?.used, v.currency)}</td><td>{v.margin?.broker_margin != null ? money(v.margin.broker_margin, v.currency) : '–'}</td></>}</tr>
        {open === v.account_id && !v.error && <tr><td colSpan={8}><Table cols={[['Instrument', r => r.symbol], ['Position value', r => money(r.value, v.currency)], ['Average loss in the worst bars', r => money(r.tail_loss, v.currency)]]}
          rows={v.positions ?? []} empty="No positions." rowKey={r => r.instrument_id} /></td></tr>}</Fragment>)}</tbody></table></div>}
    {data && !items.length && <p className="cfg-note">No open positions: nothing at risk.</p>}
    <p className="cfg-note">Historical simulation: today's positions × each past bar's price change, on the bars every held instrument shares (Risk › VaR settings sets the confidence,
      timeframe and look-back). Expected shortfall is the average loss beyond the VaR. Use the MAX_VAR_PCT, MAX_MARGIN_PCT and MAX_LEVERAGE limits to refuse orders that would go past them.</p></section>;
}

export function Stress({ ctx }: { ctx: Ctx }) {
  const [data, error, reload] = useData<Row>('trading/risk/stress', 60_000);
  const [f, setF] = useState<Row | null>(null), [err, setErr] = useState('');
  const save = (e: FormEvent) => { e.preventDefault(); setErr('');
    void api(f!.id ? `trading/risk/scenarios/${f!.id}` : 'trading/risk/scenarios', f!.id ? 'PUT' : 'POST',
      { name: f!.name, description: f!.description, shocks: f!.shocks, reason: f!.reason }).then(() => { setF(null); reload(); }).catch(x => setErr((x as Error).message)); };
  const del = (s: Row) => { const reason = window.prompt(`Delete scenario ${s.name}? Reason:`); if (reason) void api(`trading/risk/scenarios/${s.id}?reason=${encodeURIComponent(reason)}`, 'DELETE').then(reload).catch(x => setErr((x as Error).message)); };
  return <section className="intel">
    {ctx.canRisk && <div className="intel-bar"><button className="primary" onClick={() => setF({ name: '', description: '', shocks: [{ match: 'ALL', value: '', pct: '-5' }], reason: '' })}>Add a scenario</button></div>}
    {f && <form className="intel-edit" onSubmit={save}>
      <div className="cfg-pair"><Field label="Name"><input aria-label="Scenario name" required value={f.name} onChange={e => setF({ ...f, name: e.target.value })} /></Field>
        <Field label="Description"><input aria-label="Scenario description" value={f.description} onChange={e => setF({ ...f, description: e.target.value })} /></Field></div>
      {f.shocks.map((s: Row, i: number) => <div key={i} className="cfg-pair">
        <Field label="Applies to"><Choice label={`Shock ${i + 1} match`} value={s.match} options={[['ALL', 'Everything'], ['ASSET_CLASS', 'Asset class'], ['SYMBOL', 'Symbol'], ['CURRENCY', 'Quote currency']]}
          onChange={v => setF({ ...f, shocks: f.shocks.map((x: Row, j: number) => j === i ? { ...x, match: v } : x) })} /></Field>
        {s.match !== 'ALL' && <Field label="Which"><input aria-label={`Shock ${i + 1} value`} value={s.value} placeholder="FX, METAL, XAUUSD, INR…" onChange={e => setF({ ...f, shocks: f.shocks.map((x: Row, j: number) => j === i ? { ...x, value: e.target.value } : x) })} /></Field>}
        <Field label="Price change %"><input aria-label={`Shock ${i + 1} pct`} value={s.pct} onChange={e => setF({ ...f, shocks: f.shocks.map((x: Row, j: number) => j === i ? { ...x, pct: e.target.value } : x) })} /></Field></div>)}
      <button type="button" onClick={() => setF({ ...f, shocks: [...f.shocks, { match: 'SYMBOL', value: '', pct: '-3' }] })}>Add a shock</button>
      <Field label="Reason (audit log)"><input aria-label="Scenario reason" required minLength={5} value={f.reason} onChange={e => setF({ ...f, reason: e.target.value })} /></Field>
      <div className="cfg-actions"><button className="primary">Save</button><button type="button" onClick={() => setF(null)}>Cancel</button></div></form>}
    <Msg error={error || err} />
    <Table cols={[['Scenario', s => <><b>{s.name}</b><br /><small className="cfg-note">{s.description}</small></>],
      ['Shocks', s => <small>{s.shocks.map((x: Row) => `${x.match === 'ALL' ? 'everything' : x.match === 'CURRENCY' ? `quoted in ${x.value}` : x.value} ${Number(x.pct) > 0 ? '+' : ''}${x.pct}%`).join(' · ')}</small>],
      ['P&L if it happened', s => Object.keys(s.totals ?? {}).length ? Object.entries(s.totals).map(([c, v]) => <div key={c}>{signed(v, c)}</div>) : '–'],
      ['By account', s => s.by_account.length ? <details><summary>{s.by_account.length} account{s.by_account.length === 1 ? '' : 's'}</summary>
        {s.by_account.map((a: Row) => <div key={a.account_id}><small>{a.account}</small> {money(a.pnl, a.currency)}</div>)}</details> : '–'],
      ['', s => ctx.may('DELETE', '/api/trading/risk/scenarios/{scenario_id}', ctx.canRisk) && <>{<button onClick={() => setF({ ...s, reason: '' })}>Edit</button>}{!s.builtin && <button onClick={() => del(s)}>Delete</button>}</>]]}
      rows={data?.scenarios ?? []} loading={!data} empty="No scenarios." />
    {(data?.missing?.length ?? 0) > 0 && <p className="cfg-error">Not valued (no price or FX rate): {data!.missing.join('; ')}</p>}
    <p className="cfg-note">Each position takes the most specific shock that matches it (symbol, then asset class, then quote currency, then everything). Built-in scenarios can be edited but not deleted.</p></section>;
}

/* ---------- Stage 4 · Strategies: optimisation, drift ---------- */

export function Optimise({ ctx }: { ctx: Ctx }) {
  const [algos] = useData<Row>('trading/algorithms', 0), [sources] = useData<Row>('trading/sources', 0), [list, , reload] = useData<Row>('trading/optimisations', 0);
  const now = new Date(), from = new Date(now.getTime() - 30 * 864e5);
  const [f, setF] = useState<Row>({ algorithm: 'EMA_CROSSOVER', base: '{"timeframe": "H1", "fast": 9, "slow": 21}', grid: '{"fast": [5, 9, 13], "slow": [21, 34, 55]}', objective: 'SHARPE',
    source: '', from: from.toISOString().slice(0, 10), to: now.toISOString().slice(0, 10), folds: '4', in_sample_pct: '70', spread_ticks: '0', min_trades: '5', fill_model: 'NEXT_OPEN', latency_bars: '0' });
  const [out, setOut] = useState<Row | null>(null), [err, setErr] = useState(''), [busy, setBusy] = useState(false);
  const run = async (e: FormEvent) => { e.preventDefault(); setErr(''); setBusy(true);
    try { const [account_id, broker_symbol] = splitSource(f.source);
      setOut(await api('trading/optimisations', 'POST', { algorithm: f.algorithm, base_parameters: JSON.parse(f.base), grid: JSON.parse(f.grid), objective: f.objective, account_id, broker_symbol,
        range_from: `${f.from}T00:00:00Z`, range_to: `${f.to}T23:59:59Z`, walk_forward_folds: Number(f.folds), in_sample_pct: Number(f.in_sample_pct), spread_ticks: Number(f.spread_ticks), min_trades: Number(f.min_trades),
        fill_model: f.fill_model, latency_bars: Number(f.latency_bars) }));
      reload(); } catch (x) { setErr((x as Error).message); } finally { setBusy(false); } };
  return <section className="intel">
    {ctx.canOps || ctx.canRisk ? <form className="cfg-form" onSubmit={run}>
      <div className="cfg-pair"><Field label="Algorithm"><select aria-label="Optimise algorithm" value={f.algorithm} onChange={e => setF({ ...f, algorithm: e.target.value })}>{(algos?.items ?? []).map((a: Row) => <option key={a.id} value={a.id}>{a.label}</option>)}</select></Field>
        <Field label="History"><select aria-label="Optimise source" required value={f.source} onChange={e => setF({ ...f, source: e.target.value })}><option value="">Choose…</option>
          {(sources?.items ?? []).map((s: Row) => <option key={s.account_id + s.broker_symbol} value={`${s.account_id}|${s.broker_symbol}`}>{s.broker_symbol} · {s.account_code}</option>)}</select></Field></div>
      <div className="cfg-pair"><Field label="Fixed parameters (JSON)" hint="Timeframe and anything not swept"><input aria-label="Optimise base" value={f.base} onChange={e => setF({ ...f, base: e.target.value })} /></Field>
        <Field label="Values to try (JSON)" hint="Each parameter with its list; at most 400 combinations"><input aria-label="Optimise grid" value={f.grid} onChange={e => setF({ ...f, grid: e.target.value })} /></Field></div>
      <div className="cfg-pair"><Field label="Best by"><Choice label="Optimise objective" value={f.objective} options={[['SHARPE', 'Sharpe ratio'], ['NET_PNL', 'Net P&L'], ['PROFIT_FACTOR', 'Profit factor'], ['RETURN_OVER_DD', 'Return ÷ drawdown']]} onChange={v => setF({ ...f, objective: v })} /></Field>
        <Field label="From"><input aria-label="Optimise from" type="date" value={f.from} onChange={e => setF({ ...f, from: e.target.value })} /></Field>
        <Field label="To"><input aria-label="Optimise to" type="date" value={f.to} onChange={e => setF({ ...f, to: e.target.value })} /></Field></div>
      <div className="cfg-pair"><Field label="Walk-forward folds" hint="0 = one period only"><input aria-label="Optimise folds" value={f.folds} onChange={e => setF({ ...f, folds: e.target.value })} /></Field>
        <Field label="In-sample %"><input aria-label="Optimise in-sample" value={f.in_sample_pct} onChange={e => setF({ ...f, in_sample_pct: e.target.value })} /></Field>
        <Field label="Spread (ticks)"><input aria-label="Optimise spread" value={f.spread_ticks} onChange={e => setF({ ...f, spread_ticks: e.target.value })} /></Field>
        <Field label="Minimum trades"><input aria-label="Optimise min trades" value={f.min_trades} onChange={e => setF({ ...f, min_trades: e.target.value })} /></Field></div>
      <div className="cfg-pair"><Field label="Spread"><Choice label="Optimise fill model" value={f.fill_model} options={[['NEXT_OPEN', 'Fixed ticks'], ['RECORDED_SPREAD', 'Recorded on each bar']]} onChange={v => setF({ ...f, fill_model: v })} /></Field>
        <Field label="Latency (bars)"><input aria-label="Optimise latency" value={f.latency_bars} onChange={e => setF({ ...f, latency_bars: e.target.value })} /></Field></div>
      <div className="cfg-actions"><button className="primary" disabled={busy}>{busy ? 'Running…' : 'Run the optimisation'}</button></div></form>
      : <p className="cfg-note">Trading operations and risk approvers run optimisations.</p>}
    <Msg error={err} />
    {out && <>
      {out.overfit?.pbo != null && <p className={out.overfit.pbo >= 0.5 ? 'cfg-error' : 'cfg-note'} aria-label="Probability of overfitting">
        Probability the best combination is a lucky pick (PBO): <b>{Math.round(out.overfit.pbo * 100)}%</b> over {out.overfit.splits} splits of the period
        {out.overfit.pbo >= 0.5 ? ' — no better than chance: do not trust the winner.' : out.overfit.pbo >= 0.2 ? ' — treat with care.' : ' — the choice holds up out of sample.'}</p>}
      {out.robustness && <Kpis items={[['Verdict', out.robustness.verdict, 'ROBUST: out-of-sample keeps at least half of in-sample', out.robustness.verdict === 'ROBUST' ? 'up' : 'warn'],
        ['Efficiency', `${out.robustness.efficiency_pct ?? '–'}%`, 'Out-of-sample ÷ in-sample score'], ['Profitable folds', `${out.robustness.oos_profitable_folds}/${out.robustness.folds}`],
        ['Out-of-sample P&L', out.robustness.oos_net_pnl], ['Most chosen', JSON.stringify(out.robustness.most_chosen), `${out.robustness.stability_pct}% of folds`]]} />}
      {out.folds?.length > 0 && <><h4>Walk-forward</h4><Table cols={[['Fold', r => r.fold], ['Chosen on', r => <small>{r.in_sample?.map(when).join(' → ')}</small>], ['Parameters', r => <code>{JSON.stringify(r.parameters ?? {})}</code>],
        ['In-sample', r => r.in_sample_score?.toFixed?.(3) ?? r.note], ['Out-of-sample', r => r.out_of_sample_score?.toFixed?.(3) ?? '–'], ['OOS P&L', r => r.out_of_sample?.net_pnl ?? '–'], ['OOS trades', r => r.out_of_sample?.trades ?? '–']]}
        rows={out.folds} empty="" rowKey={r => String(r.fold)} /></>}
      <h4>Every combination ({out.combinations}, {out.bars} bars)</h4>
      <Table cols={[['Parameters', r => <code>{JSON.stringify(r.parameters)}</code>], ['Score', r => r.score?.toFixed?.(3) ?? 'too few trades'], ['Net P&L', r => r.metrics.net_pnl], ['Trades', r => r.metrics.trades],
        ['Win %', r => r.metrics.win_rate_pct ?? '–'], ['PF', r => r.metrics.profit_factor ?? '–'], ['Max DD %', r => r.metrics.max_drawdown_pct], ['Sharpe', r => r.metrics.sharpe ?? '–']]}
        rows={out.results.slice(0, 100)} empty="" rowKey={r => JSON.stringify(r.parameters)} />
      <p className="cfg-note">Results are advice: a person makes a new strategy version with the chosen parameters (Strategies › Strategies & evidence), which is then approved and backtested as usual.</p></>}
    <h4>Earlier runs</h4>
    <Table cols={[['When', r => <small>{when(r.created_at)}</small>], ['Algorithm', r => r.algorithm], ['History', r => `${r.broker_symbol} ${r.timeframe} · ${r.account_code}`], ['Combinations', r => r.combinations],
      ['Best', r => <code>{JSON.stringify(r.best?.parameters ?? {})}</code>], ['Walk-forward', r => r.robustness?.verdict ?? '—'], ['By', r => r.created_by]]} rows={list?.items ?? []} loading={!list} empty="No optimisation yet." />
  </section>;
}

export function Drift({ ctx }: { ctx?: Ctx }) {
  const [data, error, reload] = useData<Row>('trading/drift', 60_000);
  const cls: Record<string, string> = { DRIFT: 'live', OK: 'ok', NOT_ENOUGH_TRADES: 'off', NO_BACKTEST: 'warn', NOT_CHECKED: 'off' };
  const [pilotFor, setPilotFor] = useState<Row | null>(null), [p, setP] = useState<Row>({ max_quantity: '', max_loss: '', reason: '' });
  const [err, setErr] = useState(''), [notice, setNotice] = useState('');
  const savePilot = async (e: FormEvent, clear = false) => {
    e.preventDefault(); setErr(''); setNotice('');
    try {
      await api(`trading/deployments/${pilotFor!.deployment_id}/pilot`, 'PUT', clear ? { max_quantity: null, max_loss: null, reason: p.reason }
        : { max_quantity: p.max_quantity || null, max_loss: p.max_loss || null, reason: p.reason });
      setNotice(clear ? 'Pilot ended.' : 'Pilot set.'); setPilotFor(null); setP({ max_quantity: '', max_loss: '', reason: '' }); reload();
    } catch (x) { setErr((x as Error).message); }
  };
  return <section className="intel"><Msg error={error || err} notice={notice} />
    <Table cols={[['Deployment', r => `${r.strategy} v${r.version} · ${r.symbol} · ${r.account_code}`], ['Mode', r => r.mode?.toLowerCase()],
      ['Status', r => r.status === 'PAUSED' ? pill('paused', 'warn') : pill('active', 'ok')], ['State', r => pill(r.drift.status, cls[r.drift.status])],
      ['Live', r => r.drift.live ? `${r.drift.live.trades} trades · win ${r.drift.live.win_rate_pct ?? '–'}% · PF ${r.drift.live.profit_factor ?? '–'} · avg ${r.drift.live.avg_trade ?? '–'}` : '–'],
      ['Backtest', r => r.drift.backtest ? `win ${r.drift.backtest.win_rate_pct ?? '–'}% · PF ${r.drift.backtest.profit_factor ?? '–'} · avg ${r.drift.backtest.avg_trade ?? '–'}` : '–'],
      ['Sequential test', r => r.drift.cusum?.statistic_sd != null ? `${r.drift.cusum.statistic_sd}σ of ${r.drift.cusum.threshold_sd}σ` : '–'],
      ['Pilot', r => r.pilot ? <small>max {r.pilot.max_quantity ?? '–'} per order · loss cap {r.pilot.max_loss ?? '–'}</small> : '–'],
      ['Why', r => <small>{(r.drift.reasons ?? []).join('; ')}</small>],
      ...(ctx?.canRisk ? [['', (r: Row) => <button onClick={() => { setPilotFor(r); setP({ max_quantity: r.pilot?.max_quantity ?? '', max_loss: r.pilot?.max_loss ?? '', reason: '' }); }}>Pilot…</button>] as [string, (r: Row) => any]] : [])]}
      rows={data?.items ?? []} loading={!data} empty="No active or paused deployment." rowKey={r => r.deployment_id} />
    {pilotFor && <form className="cfg-form" aria-label="Pilot" onSubmit={e => void savePilot(e)}>
      <h4>Pilot · {pilotFor.strategy} · {pilotFor.symbol} · {pilotFor.account_code}</h4>
      <p className="cfg-note">Each order is capped at the quantity; the strategy is paused when its loss from now passes the cap (quote currency). Empty = no cap.</p>
      <div className="cfg-pair"><Field label="Largest order"><input aria-label="Pilot max quantity" value={p.max_quantity} onChange={e => setP({ ...p, max_quantity: e.target.value })} /></Field>
        <Field label="Loss cap"><input aria-label="Pilot max loss" value={p.max_loss} onChange={e => setP({ ...p, max_loss: e.target.value })} /></Field></div>
      <Field label="Reason (audit log)"><input aria-label="Pilot reason" required minLength={5} value={p.reason} onChange={e => setP({ ...p, reason: e.target.value })} /></Field>
      <div className="cfg-actions"><button className="primary">Set pilot</button>{pilotFor.pilot && <button type="button" onClick={e => void savePilot(e as unknown as FormEvent, true)}>End pilot</button>}
        <button type="button" onClick={() => setPilotFor(null)}>Cancel</button></div></form>}
    <p className="cfg-note">Checked every trading cycle against the latest backtest of the same version: the comparison of averages and a sequential test (CUSUM) of each trade.
      DRIFT raises an alert once; with Drift settings › action "Pause", the risk engine pauses the strategy and a person resumes it. A pilot that passes its loss cap is paused the same way.</p></section>;
}

/* ---------- Stage 6 · Portfolio: attribution, allocation, copy trading, broker book ---------- */

export function Attribution() {
  const [by, setBy] = useState('strategy'), [d, setD] = useState(30), [data, error] = useData<Row>(`trading/portfolio/attribution?by=${by}&days=${d}`, 60_000, [by, d]);
  return <section className="intel">
    <div className="intel-bar"><Choice label="Attribution by" value={by} options={[['strategy', 'Strategy'], ['deployment', 'Deployment'], ['instrument', 'Instrument'], ['account', 'Account'], ['source', 'Order source'], ['mode', 'Paper / broker']]} onChange={setBy} />
      <select aria-label="Attribution period" value={d} onChange={e => setD(Number(e.target.value))}>{days(d)}</select>
      <a className="link" href={`/api/trading/posttrade/export/attribution.csv?by=${by}&days=${d}`}>CSV</a></div>
    <Msg error={error} />
    {data?.rows && <Kpis items={[['Realised P&L', signed(data.total, data.currency)], ['Groups', data.rows.length]]} />}
    <Table cols={[['', r => r.label], ['Realised', r => signed(r.realised, data?.currency)], ['Share of the result', r => <div className="st-bar"><span style={{ width: `${Math.min(100, Math.abs(Number(r.share_pct)))}%` }} className={Number(r.realised) >= 0 ? 'up' : 'down'} /> {r.share_pct}%</div>],
      ['Fills', r => r.fills], ['Win rate', r => r.win_rate_pct != null ? `${r.win_rate_pct}%` : '–']]} rows={data?.rows ?? []} loading={!data} empty="No fills in this period." rowKey={r => String(r.label)} />
    {(data?.missing_fx?.length ?? 0) > 0 && <p className="cfg-error">No FX rate for {data!.missing_fx.join(', ')}: those fills are counted but not converted.</p>}</section>;
}

export function Allocation({ ctx }: { ctx: Ctx }) {
  const [data, error, reload] = useData<Row>('trading/portfolio/partitions', 30_000), [deps] = useData<Row>('config/deployments', 0);
  const [f, setF] = useState<Row | null>(null), [alloc, setAlloc] = useState<Row>({ account_id: '', method: 'WEIGHT', total: '' }), [plan, setPlan] = useState<Row | null>(null);
  const [allocating, setAllocating] = useState(false);
  const [assign, setAssign] = useState<Row | null>(null), [err, setErr] = useState(''), [msg, setMsg] = useState('');
  const fail = (x: unknown) => setErr((x as Error).message);
  const save = (e: FormEvent) => { e.preventDefault(); setErr('');
    void api(f!.id ? `trading/portfolio/partitions/${f!.id}?version=${f!.version}` : 'trading/portfolio/partitions', f!.id ? 'PUT' : 'POST',
      { account_id: f!.account_id, name: f!.name, capital: f!.capital, weight: f!.weight || '1', max_drawdown_pct: f!.max_drawdown_pct || null, status: f!.status, note: f!.note ?? '', reason: f!.reason })
      .then(() => { setF(null); reload(); }).catch(fail); };
  const changeAllocation = (patch: Row) => {
    setAlloc({ ...alloc, ...patch });
    setPlan(null);
  };
  const preview = async (apply: boolean) => {
    if (allocating || (apply && (!plan || plan.applied))) return;
    const reason = apply ? window.prompt('Reason for the new allocation (audit log)') : '';
    if (apply && (!reason || reason.trim().length < 5)) return;
    setAllocating(true); setErr(''); setPlan(null);
    try {
      setPlan(await api('trading/portfolio/allocate', 'POST', { ...alloc, apply, reason }));
      if (apply) { setMsg('Allocation applied.'); reload(); }
    } catch (error) { fail(error); }
    finally { setAllocating(false); }
  };
  const accountParts = (aid: string) => (data?.items ?? []).filter((p: Row) => p.account_id === aid);
  return <section className="intel">
    {ctx.canRisk && <div className="intel-bar"><button className="primary" onClick={() => setF({ account_id: '', name: '', capital: '', weight: '1', max_drawdown_pct: '', status: 'ACTIVE', reason: '' })}>Add a partition</button></div>}
    {f && <form className="intel-edit" onSubmit={save}>
      <div className="cfg-pair"><Field label="Account"><AccountPick value={f.account_id} change={v => setF({ ...f, account_id: v })} label="Partition account" /></Field>
        <Field label="Name"><input aria-label="Partition name" required value={f.name} onChange={e => setF({ ...f, name: e.target.value })} /></Field></div>
      <div className="cfg-pair"><Field label="Capital (account currency)"><input aria-label="Partition capital" required value={f.capital} onChange={e => setF({ ...f, capital: e.target.value })} /></Field>
        <Field label="Weight" hint="Used by allocation by weight"><input aria-label="Partition weight" value={f.weight} onChange={e => setF({ ...f, weight: e.target.value })} /></Field>
        <Field label="Own drawdown limit %" hint="Blank: none. Past it, new entries are refused"><input aria-label="Partition drawdown" value={f.max_drawdown_pct ?? ''} onChange={e => setF({ ...f, max_drawdown_pct: e.target.value })} /></Field>
        <Field label="State"><Choice label="Partition status" value={f.status} options={[['ACTIVE', 'Active'], ['PAUSED', 'Paused (no new entries)']]} onChange={v => setF({ ...f, status: v })} /></Field></div>
      <Field label="Reason (audit log)"><input aria-label="Partition reason" required minLength={5} value={f.reason} onChange={e => setF({ ...f, reason: e.target.value })} /></Field>
      <div className="cfg-actions"><button className="primary">Save</button><button type="button" onClick={() => setF(null)}>Cancel</button></div></form>}
    <Msg error={error || err} notice={msg} />
    <Table cols={[['Account', r => r.account_code], ['Partition', r => <><b>{r.name}</b> {r.status === 'PAUSED' && pill('paused', 'warn')}</>], ['Capital', r => money(r.capital)], ['Equity', r => money(r.equity)],
      ['Drawdown', r => `${r.drawdown_pct ?? 0}%${r.max_drawdown_pct ? ` / ${r.max_drawdown_pct}%` : ''}`], ['Weight', r => r.weight],
      ['Deployments', r => <small>{r.deployments.map((d: Row) => `${d.strategy} ${d.symbol} ×${Number(d.weight)}`).join(' · ') || '–'}</small>],
      ['', r => ctx.may('DELETE', '/api/trading/portfolio/partitions/{partition_id}', ctx.canRisk) && <><button onClick={() => setF({ ...r, reason: '' })}>Edit</button><button onClick={() => { const reason = window.prompt(`Delete ${r.name}? Reason:`); if (reason) void api(`trading/portfolio/partitions/${r.id}?reason=${encodeURIComponent(reason)}`, 'DELETE').then(reload).catch(fail); }}>Delete</button></>]]}
      rows={data?.items ?? []} loading={!data} empty="No partitions: deployments size from the whole account." />
    {ctx.canRisk && <>
      <h4>Assign a deployment</h4>
      <div className="intel-bar"><select aria-label="Assign deployment" value={assign?.id ?? ''} onChange={e => { const d = (deps?.items ?? []).find((x: Row) => x.id === e.target.value); setAssign(d ? { id: d.id, account_id: d.account_id, partition_id: d.partition_id ?? '', weight: d.weight ?? '1', reason: '' } : null); }}>
        <option value="">Choose a deployment…</option>{(deps?.items ?? []).map((d: Row) => <option key={d.id} value={d.id}>{d.strategy_code} v{d.version_number} · {d.instrument_symbol} · {d.account_code}</option>)}</select>
        {assign && <><select aria-label="Assign partition" value={assign.partition_id} onChange={e => setAssign({ ...assign, partition_id: e.target.value })}><option value="">Whole account</option>
          {accountParts(assign.account_id).map((p: Row) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
          <input aria-label="Assign weight" title="Size × weight; 0 stops new entries" value={assign.weight} onChange={e => setAssign({ ...assign, weight: e.target.value })} style={{ width: '5em' }} />
          <input aria-label="Assign reason" placeholder="Reason" value={assign.reason} onChange={e => setAssign({ ...assign, reason: e.target.value })} />
          <button disabled={assign.reason.trim().length < 5} onClick={() => void api(`trading/portfolio/deployments/${assign.id}/allocation`, 'PUT', { partition_id: assign.partition_id || null, weight: assign.weight, reason: assign.reason })
            .then(() => { setAssign(null); setMsg('Deployment assigned.'); reload(); }).catch(fail)}>Save</button></>}</div>
      <h4>Rebalance capital</h4>
      <fieldset className="intel-bar" disabled={allocating}><AccountPick value={alloc.account_id} change={v => changeAllocation({ account_id: v })} label="Allocate account" />
        <Choice label="Allocation method" value={alloc.method} options={[['EQUAL', 'Equal shares'], ['WEIGHT', 'By weight'], ['RISK_PARITY', 'Risk parity (inverse volatility)']]} onChange={v => changeAllocation({ method: v })} />
        <input aria-label="Allocation total" placeholder="Total capital" value={alloc.total} onChange={e => changeAllocation({ total: e.target.value })} />
        <button disabled={!alloc.account_id || !alloc.total} onClick={() => void preview(false)}>Preview</button>
        <button className="primary" disabled={!plan || plan.applied} onClick={() => void preview(true)}>Apply</button></fieldset>
      <p className="cfg-note">Changing the account, method or capital clears the preview. Apply recalculates from current partition data.</p>
      {plan && <Table cols={[['Partition', r => r.name], ['Now', r => money(r.before)], ['After', r => <b>{money(r.after)}</b>], ['Share', r => `${r.share_pct}%`]]} rows={plan.plan} empty="" rowKey={r => r.partition_id} />}
      {plan && Number(plan.residual) > 0 && <p className="cfg-note">Not allocated after rounding: {money(plan.residual)} (stays unassigned).</p>}
    </>}
    <p className="cfg-note">Partitions are COREI's own book-keeping: they size orders and carry their own drawdown limit; no money moves at the broker.</p></section>;
}

export function CopyTrading({ ctx }: { ctx: Ctx }) {
  const [data, error, reload] = useData<Row>('trading/portfolio/copy-links', 30_000);
  const [f, setF] = useState<Row | null>(null), [err, setErr] = useState('');
  const save = (e: FormEvent) => { e.preventDefault(); setErr('');
    const body = { master_account_id: f!.master_account_id, follower_account_id: f!.follower_account_id, method: f!.method, ratio: f!.ratio || '1', fixed_qty: f!.fixed_qty || null,
      mode: f!.mode, reverse: !!f!.reverse, max_qty: f!.max_qty || null, symbols: String(f!.symbols ?? '').split(',').map((s: string) => s.trim()).filter(Boolean), enabled: f!.enabled, reason: f!.reason };
    void api(f!.id ? `trading/portfolio/copy-links/${f!.id}?version=${f!.version}` : 'trading/portfolio/copy-links', f!.id ? 'PUT' : 'POST', body).then(() => { setF(null); reload(); }).catch(x => setErr((x as Error).message)); };
  return <section className="intel">
    {ctx.canRisk && <div className="intel-bar"><button className="primary" onClick={() => setF({ master_account_id: '', follower_account_id: '', method: 'FIXED_RATIO', ratio: '1', mode: 'PAPER', reverse: false, max_qty: '', symbols: '', enabled: true, reason: '' })}>Add a follower</button></div>}
    {f && <form className="intel-edit" onSubmit={save}>
      <div className="cfg-pair"><Field label="Master (copied)"><AccountPick value={f.master_account_id} change={v => setF({ ...f, master_account_id: v })} label="Copy master" /></Field>
        <Field label="Follower"><AccountPick value={f.follower_account_id} change={v => setF({ ...f, follower_account_id: v })} label="Copy follower" /></Field></div>
      <div className="cfg-pair"><Field label="Size"><Choice label="Copy method" value={f.method} options={[['FIXED_RATIO', 'Master × ratio'], ['EQUITY_RATIO', 'By equity × ratio'], ['FIXED_QTY', 'Fixed quantity']]} onChange={v => setF({ ...f, method: v })} /></Field>
        {f.method === 'FIXED_QTY' ? <Field label="Quantity"><input aria-label="Copy quantity" value={f.fixed_qty ?? ''} onChange={e => setF({ ...f, fixed_qty: e.target.value })} /></Field>
          : <Field label="Ratio"><input aria-label="Copy ratio" value={f.ratio} onChange={e => setF({ ...f, ratio: e.target.value })} /></Field>}
        <Field label="Largest copy"><input aria-label="Copy max" value={f.max_qty ?? ''} onChange={e => setF({ ...f, max_qty: e.target.value })} /></Field>
        <Field label="Follower orders"><Choice label="Copy mode" value={f.mode} options={[['PAPER', 'Paper'], ['BROKER', 'Real (broker)']]} onChange={v => setF({ ...f, mode: v })} /></Field></div>
      <div className="cfg-pair"><Field label="Only these symbols" hint="Comma-separated; blank = all"><input aria-label="Copy symbols" value={Array.isArray(f.symbols) ? f.symbols.join(', ') : f.symbols} onChange={e => setF({ ...f, symbols: e.target.value })} /></Field>
        <label className="intel-check"><input type="checkbox" checked={!!f.reverse} onChange={e => setF({ ...f, reverse: e.target.checked })} /> Reverse (opposite side)</label>
        <label className="intel-check"><input type="checkbox" checked={!!f.enabled} onChange={e => setF({ ...f, enabled: e.target.checked })} /> On</label></div>
      <Field label="Reason (audit log)"><input aria-label="Copy reason" required minLength={5} value={f.reason} onChange={e => setF({ ...f, reason: e.target.value })} /></Field>
      <div className="cfg-actions"><button className="primary">Save</button><button type="button" onClick={() => setF(null)}>Cancel</button></div></form>}
    <Msg error={error || err} />
    <Table cols={[['Master → follower', r => <b>{r.master_code} → {r.follower_code}</b>], ['Size', r => r.method === 'FIXED_QTY' ? `fixed ${r.fixed_qty}` : `${r.method === 'EQUITY_RATIO' ? 'equity × ' : '× '}${r.ratio}`],
      ['Mode', r => r.mode.toLowerCase()], ['Options', r => <small>{[r.reverse && 'reverse', r.max_qty && `max ${r.max_qty}`, r.symbols?.length && r.symbols.join(',')].filter(Boolean).join(' · ') || '–'}</small>],
      ['State', r => r.enabled ? pill('on', 'ok') : pill('off', 'off')], ['Copies', r => r.copies],
      ['', r => ctx.may('DELETE', '/api/trading/portfolio/copy-links/{link_id}', ctx.canRisk) && <><button onClick={() => setF({ ...r, symbols: (r.symbols ?? []).join(', '), reason: '' })}>Edit</button><button onClick={() => { const reason = window.prompt('Remove this link? Reason:'); if (reason) void api(`trading/portfolio/copy-links/${r.id}?reason=${encodeURIComponent(reason)}`, 'DELETE').then(reload).catch(x => setErr((x as Error).message)); }}>Remove</button></>]]}
      rows={data?.items ?? []} loading={!data} empty="No copy links." />
    <p className="cfg-note">Each master fill becomes one follower order in the same moment, through the follower's own risk check, kill switches and order sending. Copies are never copied again; two accounts cannot copy each other.</p></section>;
}

export function BrokerBook({ ctx }: { ctx: Ctx }) {
  const [account, setAccount] = useAccountView('broker'), [data, error, reload] = useData<Row>(account ? `trading/posttrade/broker/${account}` : null, 30_000, [account]);
  const [err, setErr] = useState(''), [busy, setBusy] = useState(false);
  const snap = data?.snapshot;
  return <section className="intel">
    <div className="intel-bar"><AccountPick value={account} change={setAccount} label="Broker book account" />
      {account && ctx.may('POST', '/api/trading/posttrade/broker/{account_id}/read', ctx.canOps || ctx.canRisk) && <button disabled={busy} onClick={() => { setBusy(true); setErr(''); void api(`trading/posttrade/broker/${account}/read`, 'POST').then(reload).catch(x => setErr((x as Error).message)).finally(() => setBusy(false)); }}>{busy ? 'Reading…' : 'Read from the broker now'}</button>}</div>
    <Msg error={error || err} />
    {account && !data && !error && <p role="status">Loading broker snapshot…</p>}
    {data && !snap && <p className="cfg-note">No broker snapshot has been recorded for this account.</p>}
    {snap && !snap.ok && <p role="alert" className="cfg-error">Broker read failed {ago(snap.at)} · {snap.source} · {snap.error}</p>}
    {snap?.ok && <>
      <p className="cfg-note">Snapshot {when(snap.at)} · {snap.source}</p>
      {snap.source === 'UPSTOX' && <p className="cfg-note">Equity-segment margin in INR. Historical snapshots may include a balance label for available margin.</p>}
      {snap.evidence?.read_errors?.money && <p className="cfg-error">Funds unavailable · {snap.evidence.read_errors.money}</p>}
      {snap.ok && <Kpis items={Object.entries(snap.money ?? {}).filter(([k, v]) => v !== '' && (snap.source !== 'UPSTOX' || k !== 'balance')).map(([k, v]) => [k.replace(/_/g, ' '), num(v)] as [string, string])} />}
      <h4>Positions at the broker</h4>
      <Table cols={[['Ticket', r => r.ticket], ['Symbol', r => r.symbol], ['Side', r => r.side], ['Volume', r => r.volume], ['Open', r => r.price_open], ['Now', r => r.price_current ?? '–'], ['Profit', r => signed(r.profit)],
        ['Placed by', r => r.magic == null ? '–' : r.magic === 7770001 || r.magic === Number(r.magic) && r.comment?.startsWith?.('C') ? 'COREI' : `other (${r.magic})`]]} rows={snap.positions ?? []} empty="No positions at the broker." rowKey={r => String(r.ticket)} />
      <h4>{snap.source === 'UPSTOX' ? 'Broker orders for the current IST day' : 'Working orders at the broker'}</h4>
      {snap.evidence?.order_scope === 'UNAVAILABLE' ? <p className="cfg-error">Orders unavailable{snap.evidence.read_errors?.orders ? ` · ${snap.evidence.read_errors.orders}` : ''}</p> :
        <Table cols={[['Ticket', r => r.ticket], ['Symbol', r => r.symbol], ['State', r => r.state], ['Type', r => r.type], ['Volume remaining', r => r.volume_current], ['Price', r => r.price_open], ['Tag', r => r.comment]]}
          rows={snap.orders ?? []} empty={snap.evidence?.order_scope ? 'The broker returned an empty order list.' : 'Historical snapshot. Order coverage was unrecorded.'} rowKey={r => String(r.ticket)} />}
    </>}
    {data?.deals && <><h4>Deals</h4><Table cols={[['Time (broker)', r => <small>{when(r.at)}</small>], ['Ticket', r => r.ticket], ['Symbol', r => r.symbol], ['Side', r => r.side], ['Entry', r => r.entry], ['Volume', r => r.volume], ['Price', r => r.price],
      ['Commission', r => r.commission], ['Profit', r => signed(r.profit)], ['COREI order', r => r.client_order_id ? <code>{r.client_order_id.slice(0, 12)}…</code> : pill('outside COREI', 'warn')]]} rows={data.deals ?? []} empty="No deals stored yet." rowKey={r => String(r.ticket)} /></>}
    {!account && <p className="cfg-note">Choose an account that takes real orders (MT5 through a bridge, or Upstox).</p>}</section>;
}

/* ---------- Stage 7 · Execution: waiting, unknown, connections, routing ---------- */

export function Waiting({ ctx, open }: { ctx: Ctx; open: (id: string) => void }) {
  const [data, error, reload] = useData<Row>('trading/orders?state=APPROVED&limit=200', 10_000);
  const [err, setErr] = useState('');
  const held = (data?.items ?? []).filter((o: Row) => o.mode === 'BROKER');
  const release = (o: Row) => { const reason = window.prompt(`Send ${o.side} ${o.quantity} ${o.symbol} on ${o.account_code} to the broker? Reason:`); if (reason) void api(`trading/orders/${o.id}/release`, 'POST', { reason }).then(reload).catch(x => setErr((x as Error).message)); };
  return <section className="intel"><Msg error={error || err} />
    <Table cols={[['Placed', o => <small>{when(o.created_at)} · {o.created_by}</small>], ['Account', o => o.account_code], ['Order', o => <b className={o.side === 'BUY' ? 'up' : 'down'}>{o.side} {o.quantity} {o.symbol}</b>],
      ['Type', o => `${o.order_type.toLowerCase()}${o.limit_price ? ' ' + o.limit_price : ''}${o.stop_price ? ' stop ' + o.stop_price : ''}`], ['Waiting for', o => o.hold_for_approval ? pill('second person', 'warn') : pill('dispatcher', 'demo')],
      ['', o => <>{o.hold_for_approval && ctx.may('POST', '/api/trading/orders/{order_id}/release', ctx.canRisk) && <button className="primary" onClick={() => release(o)}>Release to broker</button>}<button onClick={() => open(o.id)}>Open</button></>]]}
      rows={held} empty="Nothing is waiting." />
    <p className="cfg-note">Four-eyes on LIVE accounts (Execution settings): an order waits here until a Risk approver who did not place it releases it. Cancelling it here is safe — nothing has reached the broker.</p></section>;
}

export function Unknown({ ctx, open }: { ctx: Ctx; open: (id: string) => void }) {
  const [data, error, reload] = useData<Row>('trading/orders?state=UNKNOWN&limit=200', 10_000);
  const [err, setErr] = useState(''), [msg, setMsg] = useState('');
  const look = (o: Row) => void api(`trading/orders/${o.id}/check-broker`, 'POST').then(r => { setMsg(`${o.symbol}: ${r.state.toLowerCase()}.`); reload(); }).catch(x => setErr((x as Error).message));
  return <section className="intel"><Msg error={error || err} notice={msg} />
    <Table cols={[['Sent', o => <small>{when(o.submitted_at ?? o.created_at)}</small>], ['Account', o => o.account_code], ['Order', o => `${o.side} ${o.quantity} ${o.symbol}`], ['Tag at the broker', o => <code>{o.broker_tag ?? '–'}</code>],
      ['Look-ups', o => `${o.checks ?? 0}${o.last_check_at ? ` · last ${ago(o.last_check_at)}` : ''}${o.last_check?.nothing_at_broker ? ' · nothing found' : ''}`],
      ['', o => <>{ctx.may('POST', '/api/trading/orders/{order_id}/check-broker', ctx.canOps || ctx.canRisk) && <button onClick={() => look(o)}>Look up now</button>}<button onClick={() => open(o.id)}>Open / resolve</button></>]]}
      rows={data?.items ?? []} loading={!data} empty="No order with an unknown outcome." />
    <p className="cfg-note">The order was sent and no answer came back. COREI looks it up at the broker by its tag every few seconds (open orders, positions and 7 days of deals) and applies what it finds.
      It is never sent again. If the broker shows nothing, check the terminal and resolve the order by hand (Risk approver).</p></section>;
}

export function Connections({ ctx }: { ctx: Ctx }) {
  const [data, error, reload] = useData<Row>('trading/execution/status', 10_000);
  const [msg, setMsg] = useState(''), [err, setErr] = useState('');
  return <section className="intel"><Msg error={error || err} notice={msg} />
    {data && <Kpis items={[['Dispatcher', data.running ? 'running' : 'stopped', 'Sends approved real orders and looks orders up every 2 s', data.running ? 'up' : 'warn'],
      ['Last send', ago(data.last_dispatch_at)], ['Last look-up', ago(data.last_sync_at)], ['Waiting for approval', data.held_for_approval ?? 0, undefined, data.held_for_approval ? 'warn' : ''],
      ['Outcome unknown', data.open?.UNKNOWN ?? 0, undefined, data.open?.UNKNOWN ? 'warn' : ''],
      ...((data.order_sending ?? []).map((o: Row) => [`Order sending ${o.environment}`, o.enabled ? 'on' : 'off', 'Setup › Order sending', o.enabled ? (o.environment === 'LIVE' ? 'warn' : 'up') : '']) as [string, string, string, string][])]} />}
    <div className="intel-bar">
      <button onClick={reload}>Refresh status</button>
      {ctx.may('POST', '/api/trading/execution/dispatch', ctx.canOps || ctx.canRisk) && <button onClick={() => { if (!window.confirm('Run dispatch for eligible broker orders and refresh broker outcomes now?')) return; void api('trading/execution/dispatch', 'POST').then(r => { setMsg(`Sent ${r.dispatch.sent}, refused ${r.dispatch.rejected}, unknown ${r.dispatch.unknown}; looked up ${r.sync.checked}.`); reload(); }).catch(x => setErr((x as Error).message)); }}>Send and look up now</button>}</div>
    {(data?.errors ?? []).length > 0 && <><h4>Recent dispatcher errors</h4><ul>{data!.errors.map((e: string, i: number) => <li key={i}><small>{e}</small></li>)}</ul></>}
    {Object.keys(data?.order_update_streams ?? {}).length > 0 && <><h4>Order updates pushed by the broker</h4>
      <Table cols={[['Account', r => <b>{r.code}</b>], ['Stream', r => pill(String(r.state).toLowerCase().replace('_', ' '), r.state === 'CONNECTED' ? 'ok' : r.state === 'STARTING' ? '' : 'warn')],
        ['Connected', r => ago(r.connected_at)], ['Last update', r => ago(r.last_message_at)], ['Updates', r => r.updates ?? 0], ['Problem', r => r.error ? <small>{r.error}</small> : '—']]}
        rows={Object.entries(data!.order_update_streams).map(([code, v]) => ({ code, ...(v as Row) }))} rowKey={r => r.code} empty="" />
      <p className="cfg-note">Upstox pushes each order change; COREI looks the order up at once (the same look-up as every 15 s), so a fill or a rejection shows in about a second. The stream never changes an order by itself. Upstox accounts stream after today's login.</p></>}
    <h4>Configured broker order routes</h4>
    <Table cols={[['Account', r => <b>{r.account_code}</b>], ['Environment', r => pill(r.environment, r.environment === 'LIVE' ? 'live' : 'demo')], ['Platform', r => r.platform],
      ['Adapter', r => r.adapter ? pill(r.adapter.replace('_', ' '), 'ok') : pill('none', 'off')], ['Why not', r => <Reasons list={r.reasons} />]]} rows={data?.accounts ?? []} loading={!data} empty="No accounts." rowKey={r => r.account_id} />
    <p className="cfg-note">MT5 demo and live orders use the official terminal through a Windows bridge (0.43 or later). Upstox uses the live order API with today’s login and requires separate broker eligibility and account approval. FIX provides market data. Orders also require account trading permission, instrument mapping and an enabled environment.</p></section>;
}

export function Routing() {
  const accounts = useAccounts(), [ins] = useData<Row>('config/instruments', 0);
  const [f, setF] = useState<Row>({ instrument_id: '', side: 'BUY', quantity: '', mode: 'PAPER', accounts: [] as string[] });
  const ready = f.instrument_id && Number(f.quantity) > 0 && f.accounts.length > 0;
  const [data, error] = useData<Row>(ready ? `trading/routing/preview?instrument_id=${f.instrument_id}&side=${f.side}&quantity=${f.quantity}&mode=${f.mode}&accounts=${f.accounts.join(',')}` : null, 5_000,
    [f.instrument_id, f.side, f.quantity, f.mode, f.accounts.join()]);
  return <section className="intel">
    <div className="cfg-pair"><Field label="Instrument"><select aria-label="Routing instrument" value={f.instrument_id} onChange={e => setF({ ...f, instrument_id: e.target.value })}><option value="">Choose…</option>{(ins?.items ?? []).map((i: Row) => <option key={i.id} value={i.id}>{i.symbol}</option>)}</select></Field>
      <Field label="Side"><Choice label="Routing side" value={f.side} options={[['BUY', 'Buy'], ['SELL', 'Sell']]} onChange={v => setF({ ...f, side: v })} /></Field>
      <Field label="Quantity"><input aria-label="Routing quantity" value={f.quantity} onChange={e => setF({ ...f, quantity: e.target.value })} /></Field>
      <Field label="Orders"><Choice label="Routing mode" value={f.mode} options={[['PAPER', 'Paper'], ['BROKER', 'Real']]} onChange={v => setF({ ...f, mode: v })} /></Field></div>
    <Field label="Accounts to compare"><div className="intel-checks">{accounts.map(a => <label key={a.id} className="intel-check"><input type="checkbox" checked={f.accounts.includes(a.id)}
      onChange={e => setF({ ...f, accounts: e.target.checked ? [...f.accounts, a.id] : f.accounts.filter((x: string) => x !== a.id) })} /> {a.code}</label>)}</div></Field>
    <Msg error={error} />
    {data && <Table cols={[['Account', r => <b>{r.account_code}</b>], ['Bid', r => r.bid ?? '–'], ['Ask', r => r.ask ?? '–'], ['Spread', r => r.spread ?? '–'], ['Avg slippage (30 d)', r => r.slippage ?? '–'],
      ['Price source', r => r.source?.toLowerCase().replace('_', ' ') ?? '–'], ['Can take it', r => r.eligible ? pill('yes', 'ok') : <small className="cfg-error">{r.why.join(', ')}</small>]]} rows={data.items} empty="" rowKey={r => r.account_id} />}
    <p className="cfg-note">The order ticket's routing (Best price, Lowest cost, Priority, Split equally) uses exactly this comparison when the order is placed, and records it on the order.</p></section>;
}

/* ---------- Stage 8 · Post-trade ---------- */

const breakLabels: Record<string, string> = {
  INTERNAL_POSITION: 'Position differs from fills', POSITION_MISMATCH: 'Position quantity differs',
  MISSING_AT_BROKER: 'Position missing at broker', NOT_IN_COREI: 'Position missing in COREI',
  FILL_MISSING: 'Missing fill', EXTERNAL_TRADE: 'External trade or position', ORDER_STATE: 'Order state differs', CASH: 'Cash differs',
  CASH_MISMATCH: 'Balance differs', FEE_MISMATCH: 'Broker charges differ from schedule', FILL_UNCONFIRMED: 'Fill not confirmed by broker',
};

function reconResult(r: Row) {
  if (!r.status) return pill('Never checked', 'off');
  if (r.status === 'FAILED') return pill('Read failed', 'live');
  if (r.status === 'BREAKS') return pill('Open breaks at run time', 'warn');
  return pill('No open breaks at run time', 'ok');
}

function reconCoverage(r: Row) {
  if (!r.at) return '—';
  const d = r.detail;
  if (!d?.broker_read) return r.kind === 'BROKER' ? 'Legacy broker run' : 'Legacy internal run';
  const internal = `${d.internal_books} internal position books`;
  if (d.broker_read === 'UNAVAILABLE') return `${internal} · broker unavailable`;
  if (d.broker_read === 'NOT_REQUESTED') return internal;
  const c = r.coverage ?? {};
  const orderLabels: Record<string, string> = {COMPARED_CURRENT_SET: 'current set', PARTIAL_TODAY_ONLY: 'current IST day only', PARTIAL: 'partial', UNAVAILABLE: 'unavailable', NOT_COMPARED: 'unverified'};
  const cash = c.cash === 'COMPARED' ? 'compared with the broker balance' : c.cash === 'NOT_COMPARABLE_MARGIN_ONLY' ? 'not comparable (broker reports margin only)'
    : c.cash === 'NO_COMPARABLE_LEDGER' ? 'unverified (no equivalent ledger)' : c.cash === 'UNAVAILABLE' ? 'unavailable' : 'unverified';
  const fees = c.fees === 'COMPARED' ? 'compared with the fee schedule' : c.fees === 'NO_FEE_SCHEDULE' ? 'no fee schedule' : 'unverified';
  const confirm = c.fill_confirmation === 'COMPARED' ? 'confirmed against broker deals' : 'unverified';
  const orders = d.working_orders;
  const orderCounts = orders?.checked != null ? ` (${orders.checked} checked${orders.skipped ? `, ${orders.skipped} skipped` : ''})` : '';
  const dealWindow = c.deals === 'PARTIAL_TODAY_ONLY' ? ', current IST day read' : c.deals === 'PARTIAL_DAY_ROLLOVER' ? ', day-boundary read' : '';
  return `${internal} · ${d.broker_positions} broker position rows · ${d.cached_deals_checked} cached deals checked${dealWindow} · working orders ${orderLabels[c.working_orders] ?? 'unrecorded'}${orderCounts} · cash ${cash} · fees ${fees} · fills ${confirm}`;
}

function PtOverview({ ctx }: { ctx: Ctx }) {
  const [ov, error, reload] = useData<Row>('trading/posttrade/overview', 20_000);
  const [msg, setMsg] = useState(''), [err, setErr] = useState(''), [busy, setBusy] = useState('');
  const run = async (account: Row) => {
    setBusy(account.account_id); setMsg(''); setErr('');
    try {
      const result = await api(`trading/posttrade/reconcile/${account.account_id}`, 'POST');
      if (result.error) setErr(`${account.code}: ${result.error}`);
      else setMsg(`${account.code}: ${result.checked} checks, ${result.open_breaks} open breaks.`);
      reload();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy('');
    }
  };
  return <section className="intel">
    <div className="intel-bar">
      <button onClick={() => openAccountView('breaks', '')}>Review open breaks</button>
      <button onClick={() => goto('Post-trade', 'runs')}>Check run history</button>
      <button onClick={() => goto('Execution', 'unknown')}>Investigate unknown orders</button>
      <button onClick={reload}>Refresh dashboard</button>
    </div>
    <Msg error={error || err} notice={msg} />
    {ov && <Kpis items={[['Open breaks', ov.open_total, 'Discrepancies waiting for review', ov.open_total ? 'warn' : ''],
      ['Outcome unknown', ov.unknown_orders, 'Orders awaiting confirmation', ov.unknown_orders ? 'warn' : ''],
      ['Fills today (UTC)', ov.fills_today], ['Average latency today', ov.avg_latency_today_ms != null ? `${ov.avg_latency_today_ms} ms` : '–', 'Submitted to filled']]} />}
    <h4>Reconciliation by account</h4>
    <Table cols={[['Account', r => <>{r.code} <small className="cfg-note">{r.environment}</small></>], ['Last run', r => ago(r.at)],
      ['Coverage', r => <small>{reconCoverage(r)}</small>],
      ['Result', r => <>{reconResult(r)}{r.detail?.error && <div className="cfg-error">{r.detail.error}</div>}</>],
      ['Open breaks now', r => <button onClick={() => openAccountView('breaks', r.account_id)}>{r.breaks} · Review</button>],
      ['Actions', r => <>{ctx.may('POST', '/api/trading/posttrade/reconcile/{account_id}', ctx.canOps || ctx.canRisk) && <button disabled={!!busy} onClick={() => void run(r)}>{busy === r.account_id ? 'Checking…' : 'Reconcile now'}</button>}</>]]}
      rows={ov?.accounts ?? []} loading={!ov} empty={error ? 'Account comparison status is unavailable.' : ov ? 'No accounts configured.' : 'Loading reconciliation status…'} rowKey={r => r.account_id} />
    <p className="cfg-note">Broker runs compare net positions, link deals to COREI fills, compare matched working orders by presence, side, symbol and remaining quantity,
      check the broker balance against the cash ledger (anchor + every broker deal + recorded movements), the broker's charges against the fee schedule, and that every COREI fill has a broker deal.</p>
  </section>;
}

function Breaks({ ctx }: { ctx: Ctx }) {
  const [state, setState] = useState('OPEN'), [account, setAccount] = useAccountView('breaks');
  const [data, error, reload] = useData<Row>(`trading/posttrade/breaks?state=${state}${account ? `&account_id=${account}` : ''}`, 20_000, [state, account]);
  const [err, setErr] = useState(''), [notice, setNotice] = useState(''), [busy, setBusy] = useState('');
  const act = async (b: Row, action: string, text: string) => {
    const note = window.prompt(`${text}. Enter an audit note (at least 5 characters).`)?.trim();
    if (!note) return;
    setErr(''); setNotice('');
    if (note.length < 5) { setErr('Enter an audit note of at least 5 characters.'); return; }
    setBusy(b.id);
    try {
      await api(`trading/posttrade/breaks/${b.id}`, 'POST', { action, note });
      setNotice(`${breakLabels[b.kind] ?? b.kind}: decision recorded.`);
      reload();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy('');
    }
  };
  return <section className="intel">
    <div className="intel-bar"><Choice label="Break state" value={state} options={[['OPEN', 'Open'], ['ACCEPTED', 'Accepted'], ['RESOLVED', 'Resolved'], ['', 'All']]} onChange={setState} />
      <AccountPick value={account} change={setAccount} label="Break account" all />
      <button onClick={() => goto('Post-trade', 'runs')}>Check run history</button>
      <a className="link" href={`/api/trading/posttrade/export/breaks.csv?state=${state}${account ? `&account_id=${account}` : ''}`}>Export this view</a></div>
    <Msg error={error || err} notice={notice} />
    <Table cols={[['Account', b => b.account_code], ['Kind', b => pill(breakLabels[b.kind] ?? b.kind, ['POSITION_MISMATCH', 'MISSING_AT_BROKER', 'NOT_IN_COREI'].includes(b.kind) ? 'live' : 'warn')],
      ['Evidence', b => <>{b.symbol ?? b.broker_symbol ?? b.key}
        {b.detail?.ticket && <div><code>{b.detail.ticket}</code> <small>{when(b.detail.at)}</small></div>}
        {b.detail?.order_id && <button onClick={() => openOrder(b.detail.order_id)}>Open order</button>}
        {b.broker_symbol && <button onClick={() => openAccountView('broker', b.account_id)}>Broker book</button>}</>],
      ['COREI value', b => b.corei_value ?? '–'], ['Comparison value', b => <>{b.broker_value ?? '–'} <small>{b.kind === 'INTERNAL_POSITION' ? 'COREI fills' : 'broker'}</small></>], ['Difference', b => b.difference ?? '–'], ['First seen · last seen', b => <small>{when(b.first_seen)} · {ago(b.last_seen)}</small>],
      ['State', b => <>{pill(b.state, b.state === 'OPEN' ? 'warn' : 'off')}{b.resolution && <><br /><small className="cfg-note">{b.resolution} · {b.resolved_by}</small></>}</>],
      ['Actions', b => b.state === 'OPEN' && ctx.canRisk && <>
        {b.kind === 'FILL_MISSING' && <button disabled={!!busy} className="primary" onClick={() => void act(b, 'APPLY_FILL', 'Apply the broker deal to the COREI order')}>Apply fill</button>}
        {['NOT_IN_COREI', 'POSITION_MISMATCH'].includes(b.kind) && <button disabled={!!busy} onClick={() => void act(b, 'ADOPT_POSITION', 'Record the broker position in COREI without sending an order')}>Adopt position</button>}
        <button disabled={!!busy} onClick={() => void act(b, 'ACCEPT', 'Accept as a known discrepancy')}>Accept as known</button>
        <button disabled={!!busy} onClick={() => void act(b, 'RESOLVE', 'Close this break with an operator note')}>Mark resolved</button></>]]}
      rows={data?.items ?? []} loading={!data} empty={error ? 'Breaks could not be loaded.' : !data ? 'Loading breaks…' : state === 'OPEN' ? 'No open breaks. The latest run shows the coverage for each account.' : 'No breaks match this view.'} />
    <p className="cfg-note"><b>Position mismatch / missing at broker / not in COREI</b>: net positions differ (COREI's magic number on MT5). <b>Fill missing</b>: the broker has a deal for a COREI order that COREI has not applied.
      <b> External trade</b>: a deal or position placed outside COREI. <b>Internal</b>: a COREI position differs from its own fills.
      <b> Balance differs</b>: the broker's balance is not explained by the cash ledger — find the movement on the broker statement and record it under Cash ledger.
      <b> Broker charges differ</b>: commission and fees on a fill differ from the fee schedule in force. <b>Fill not confirmed</b>: a COREI fill has no broker deal after the confirmation window. Review the broker deal or position before applying a correction. Accepting a known discrepancy records your decision and suppresses repeat alerts for the same values.</p></section>;
}

function CashLedger({ ctx }: { ctx: Ctx }) {
  const [account, setAccount] = useAccountView('cash');
  const [data, error, reload] = useData<Row>(account ? `trading/posttrade/cash/${account}` : null, 30_000, [account]);
  const blank = { kind: 'DEPOSIT', amount: '', currency: 'USD', at: '', reason: '' };
  const [f, setF] = useState<Row>(blank), [anchor, setAnchor] = useState<Row>({ balance: '', reason: '' });
  const [err, setErr] = useState(''), [notice, setNotice] = useState(''), [busy, setBusy] = useState(false);
  const send = async (e: FormEvent, path: string, body: Row, done: string, reset: () => void) => {
    e.preventDefault(); setErr(''); setNotice(''); setBusy(true);
    try { await api(path, 'POST', body); setNotice(done); reset(); reload(); } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  };
  const a = data?.anchor;
  return <section className="intel">
    <div className="intel-bar"><AccountPick value={account} change={setAccount} label="Cash account" /></div>
    <Msg error={error || err} notice={notice} />
    {account && data && <>
      <p className="cfg-note">{a ? <>Anchor {money(a.balance, a.currency ?? '')} at {when(a.at)} · set by {a.set_by}{a.reason ? ` · ${a.reason}` : ''}</>
        : 'No anchor yet: the next broker reconciliation sets it from the broker balance.'}</p>
      <h4>Broker deals since the anchor</h4>
      <Table cols={[['Kind', r => r.kind], ['Deals', r => r.n], ['Amount', r => num(r.amount, 2)]]} rows={data.deals_since_anchor ?? []} empty="No broker deals since the anchor." rowKey={r => r.kind} />
      <h4>Recorded cash movements</h4>
      <Table cols={[['When', r => <small>{when(r.at)}</small>], ['Kind', r => r.kind], ['Amount', r => money(r.amount, r.currency)], ['Recorded by', r => r.recorded_by], ['Reason', r => <small>{r.reason}</small>]]}
        rows={data.movements ?? []} empty="No cash movements recorded." rowKey={r => r.id} />
      {ctx.canRisk && <>
        <form className="cfg-form" onSubmit={e => void send(e, 'trading/posttrade/cash-movements', { account_id: account, ...f, at: f.at ? new Date(f.at).toISOString() : new Date().toISOString() },
          'Cash movement recorded.', () => setF(blank))}>
          <h4>Record a cash movement</h4>
          <div className="cfg-pair"><Field label="Kind"><select aria-label="Cash kind" value={f.kind} onChange={e => setF({ ...f, kind: e.target.value })}>
            {['DEPOSIT', 'WITHDRAWAL', 'CORRECTION', 'CHARGE', 'CREDIT', 'INTEREST', 'TAX', 'OTHER'].map(k => <option key={k}>{k}</option>)}</select></Field>
            <Field label="Amount" hint="Positive adds to the balance, negative takes from it"><input aria-label="Cash amount" required value={f.amount} onChange={e => setF({ ...f, amount: e.target.value })} /></Field></div>
          <div className="cfg-pair"><Field label="Currency"><input aria-label="Cash currency" required value={f.currency} onChange={e => setF({ ...f, currency: e.target.value.toUpperCase() })} /></Field>
            <Field label="When" hint="As on the broker statement; empty = now"><input aria-label="Cash at" type="datetime-local" value={f.at} onChange={e => setF({ ...f, at: e.target.value })} /></Field></div>
          <Field label="Reason (audit log)"><input aria-label="Cash reason" required minLength={5} value={f.reason} onChange={e => setF({ ...f, reason: e.target.value })} /></Field>
          <button className="primary" disabled={busy}>Record movement</button></form>
        <form className="cfg-form" onSubmit={e => void send(e, `trading/posttrade/cash-anchor/${account}`, anchor, 'Cash check re-anchored.', () => setAnchor({ balance: '', reason: '' }))}>
          <h4>Re-anchor on a verified balance</h4>
          <div className="cfg-pair"><Field label="Balance" hint="From a broker statement you have checked"><input aria-label="Anchor balance" required value={anchor.balance} onChange={e => setAnchor({ ...anchor, balance: e.target.value })} /></Field>
            <Field label="Reason (audit log)"><input aria-label="Anchor reason" required minLength={5} value={anchor.reason} onChange={e => setAnchor({ ...anchor, reason: e.target.value })} /></Field></div>
          <button disabled={busy}>Re-anchor</button></form></>}
    </>}
    <p className="cfg-note">Expected balance = anchor + every broker deal since (trades, deposits, charges, corrections) + movements recorded here. A difference above the cash tolerance is a Balance differs break.</p>
  </section>;
}

function Runs() {
  const [data, error] = useData<Row>('trading/posttrade/runs', 30_000);
  return <section className="intel"><Msg error={error} />
    <Table cols={[['When', r => <small>{when(r.at)}</small>], ['Account', r => r.account_code], ['Coverage', reconCoverage], ['Result', reconResult],
      ['Checks', r => r.checked], ['Open breaks', r => <button onClick={() => openAccountView('breaks', r.account_id)}>{r.breaks} at run · Review current</button>],
      ['New or error', r => <small>{[r.detail?.error, ...(r.detail?.new ?? [])].filter(Boolean).join(' · ')}</small>], ['By', r => r.actor]]} rows={data?.items ?? []} loading={!data} empty={error ? 'Run history is unavailable.' : data ? 'No reconciliation runs yet.' : 'Loading run history…'} />
    <p className="cfg-note">MT5 reads up to 90 days of deals to reach the last verified point. Upstox reads only the current IST day. Cached deals linked to COREI orders remain eligible for checks.</p>
  </section>;
}

function Tca() {
  const [by, setBy] = useState('account'), [d, setD] = useState(30), [mode, setMode] = useState('');
  const [data, error] = useData<Row>(`trading/posttrade/tca?by=${by}&days=${d}${mode ? `&mode=${mode}` : ''}`, 60_000, [by, d, mode]);
  return <section className="intel">
    <div className="intel-bar"><Choice label="TCA by" value={by} options={[['account', 'Account'], ['broker', 'Broker'], ['instrument', 'Instrument'], ['strategy', 'Strategy'], ['hour', 'Hour (UTC)'], ['day', 'Day'], ['side', 'Side'], ['adapter', 'Adapter'], ['source', 'Order source'], ['mode', 'Paper / real']]} onChange={setBy} />
      <select aria-label="TCA period" value={d} onChange={e => setD(Number(e.target.value))}>{days(d)}</select>
      <Choice label="TCA mode" value={mode} options={[['', 'Paper and real'], ['BROKER', 'Real only'], ['PAPER', 'Paper only']]} onChange={setMode} />
      <a className="link" href={`/api/trading/posttrade/export/tca.csv?by=${by}&days=${d}${mode ? `&mode=${mode}` : ''}`}>Export this view</a></div>
    <Msg error={error} />
    {data && <Kpis items={[['Slippage cost', money(data.slippage_cost_total, data.currency), 'Positive = paid versus the arrival price'], ['Commission and fees', money(data.commission_total, data.currency)]]} />}
    <Table cols={[['', r => <b>{r.label}</b>], ['Orders', r => r.orders ?? '–'], ['Fill rate', r => r.fill_rate_pct != null ? `${r.fill_rate_pct}%` : '–'], ['Refused', r => r.reject_rate_pct != null ? `${r.reject_rate_pct}%` : '–'],
      ['Fills', r => r.fills], ['Avg slippage', r => r.avg_slippage_bps != null ? `${r.avg_slippage_bps} bp` : '–'], ['Slippage cost', r => money(r.slippage_cost)], ['Better / worse', r => `${r.price_improved} / ${r.worse_than_arrival}`],
      ['Latency avg · p95 · max', r => r.latency_avg_ms != null ? `${r.latency_avg_ms} · ${r.latency_p95_ms} · ${r.latency_max_ms} ms` : '–'], ['Commission', r => money(r.commission)]]}
      rows={data?.rows ?? []} loading={!data} empty="No fills in this period." rowKey={r => String(r.label)} />
    <p className="cfg-note">{data?.note} Latency is from SUBMITTED to the fill. Commission comes from the broker's deals (real MT5 accounts).</p></section>;
}

function Journal() {
  const [account, setAccount] = useState(''), [d, setD] = useState(30);
  const [data, error] = useData<Row>(`trading/posttrade/journal?days=${d}${account ? `&account_id=${account}` : ''}`, 60_000, [account, d]);
  const s = data?.summary;
  return <section className="intel">
    <div className="intel-bar"><AccountPick value={account} change={setAccount} label="Journal account" all /><select aria-label="Journal period" value={d} onChange={e => setD(Number(e.target.value))}>{days(d)}</select>
      <a className="link" href={`/api/trading/posttrade/export/trades.csv?days=${d}${account ? `&account_id=${account}` : ''}`}>CSV</a></div>
    <Msg error={error} />
    {s && <Kpis items={[['Closed trades', s.closed], ['Open', s.open], ['Win rate', s.win_rate_pct != null ? `${s.win_rate_pct}%` : '–'], ['Net after costs', signed(s.net)], ['Average hold', s.avg_minutes != null ? `${s.avg_minutes} min` : '–']]} />}
    <Table cols={[['Opened', t => <small>{when(t.opened_at)}</small>], ['Closed', t => t.open ? pill('open', 'demo') : <small>{when(t.closed_at)}</small>], ['Account', t => t.account], ['Strategy', t => t.strategy],
      ['Instrument', t => <>{t.symbol} <small className="cfg-note">{t.mode.toLowerCase()}</small></>], ['Side', t => <b className={t.side === 'LONG' ? 'up' : 'down'}>{t.side}</b>], ['Size', t => t.max_qty],
      ['Entry → exit', t => `${num(t.avg_entry, 5)} → ${t.avg_exit != null ? num(t.avg_exit, 5) : '…'}`], ['P&L', t => signed(t.realised, t.currency)], ['Costs', t => num(t.costs)],
      ['Best / worst move', t => t.mfe != null ? `+${num(t.mfe, 5)} / −${num(t.mae, 5)}` : '–'], ['Held', t => `${t.duration_minutes} min`]]}
      rows={data?.trips ?? []} loading={!data} empty="No trades in this period." rowKey={(t, i) => `${t.account}${t.symbol}${t.opened_at}${i}`} />
    <p className="cfg-note">A trade runs from flat to flat in one book (account × instrument × strategy × paper/real); a reversal closes it and opens the next. Best and worst move are the price's excursion while open (M1 bars).</p></section>;
}

function Statements() {
  const today = new Date().toISOString().slice(0, 10), month = new Date(Date.now() - 30 * 864e5).toISOString().slice(0, 10);
  const [f, setF] = useState({ account: '', from: month, to: today });
  const [data, error] = useData<Row>(f.account ? `trading/posttrade/statement/${f.account}?day_from=${f.from}&day_to=${f.to}` : null, 0, [f.account, f.from, f.to]);
  return <section className="intel">
    <div className="intel-bar"><AccountPick value={f.account} change={v => setF({ ...f, account: v })} label="Statement account" />
      <input aria-label="Statement from" type="date" value={f.from} onChange={e => setF({ ...f, from: e.target.value })} /><input aria-label="Statement to" type="date" value={f.to} onChange={e => setF({ ...f, to: e.target.value })} />
      {f.account && <a className="link" href={`/api/trading/posttrade/export/statement.csv?account_id=${f.account}&day_from=${f.from}&day_to=${f.to}`}>CSV</a>}
      {data && <button onClick={() => window.print()}>Print</button>}</div>
    <Msg error={error} />
    {data?.days && <>
      <h4>{data.account} · {data.from} to {data.to} · {data.currency}</h4>
      <Table cols={[['Day (UTC)', r => r.day], ['Books', r => (r.modes ?? []).map((m: string) => m === 'PAPER' ? 'Paper' : 'Broker').join(' + ') || '—'],
        ['Missing FX', r => r.missing_fx?.join(', ') || '—'], ['Fills', r => r.fills], ['Quantity', r => num(r.quantity)], ['Turnover', r => money(r.turnover)], ['Realised', r => signed(r.realised)], ['Commission', r => num(r.commission)],
        ['Swap', r => num(r.swap)], ['Net', r => signed(r.net)], ['COREI equity', r => r.corei_equity != null ? money(r.corei_equity) : '–'], ['Broker balance · equity', r => r.broker_balance ? `${num(r.broker_balance)} · ${num(r.broker_equity)}` : '–']]}
        rows={data.days} empty="Nothing in this period." rowKey={r => r.day} />
      <p><b>{data.missing_fx?.length ? 'Partial totals' : 'Totals'}</b>: {data.totals.fills} fills · turnover {money(data.totals.turnover)} · realised {money(data.totals.realised)} · costs {money(Number(data.totals.commission) + Number(data.totals.swap))} · net {money(data.totals.net)}</p>
      <p className="cfg-note">{data.note}{data.missing_fx?.length ? ` No FX rate for ${data.missing_fx.join(', ')}. Turnover and realised P&L exclude those currencies.` : ''}</p></>}
    {!f.account && <p className="cfg-note">Choose an account for its daily statement.</p>}</section>;
}

function AuditTrail() {
  const [f, setF] = useState({ days: 7, search: '', state: '', actor: '', account: '' });
  const q = `days=${f.days}${f.search ? `&search=${encodeURIComponent(f.search)}` : ''}${f.state ? `&state=${f.state}` : ''}${f.actor ? `&actor=${encodeURIComponent(f.actor)}` : ''}${f.account ? `&account_id=${f.account}` : ''}`;
  const [data, error] = useData<Row>(`trading/posttrade/events?${q}`, 30_000, [q]);
  return <section className="intel">
    <div className="intel-bar"><input aria-label="Audit search" placeholder="Order ID, client ID, broker tag or number" value={f.search} onChange={e => setF({ ...f, search: e.target.value })} />
      <select aria-label="Audit state" value={f.state} onChange={e => setF({ ...f, state: e.target.value })}><option value="">Every state</option>{['NEW', 'APPROVED', 'REJECTED', 'SUBMITTED', 'ACKNOWLEDGED', 'PARTIALLY_FILLED', 'FILLED', 'CANCEL_PENDING', 'REPLACE_PENDING', 'CANCELLED', 'EXPIRED', 'UNKNOWN'].map(s => <option key={s}>{s}</option>)}</select>
      <input aria-label="Audit actor" placeholder="Who (user, risk, broker…)" value={f.actor} onChange={e => setF({ ...f, actor: e.target.value })} />
      <AccountPick value={f.account} change={v => setF({ ...f, account: v })} label="Audit account" all />
      <select aria-label="Audit period" value={f.days} onChange={e => setF({ ...f, days: Number(e.target.value) })}>{days(f.days)}</select>
      <a className="link" href={`/api/trading/posttrade/export/events.csv?${q}`}>Export this view</a></div>
    <Msg error={error} />
    <Table cols={[['Time', e => <small>{when(e.at)}</small>], ['Order', e => <><button onClick={() => openOrder(e.order_id)}><code>{e.client_order_id.slice(0, 14)}…</code></button><br /><small className="cfg-note">{e.side} {e.quantity} {e.symbol} · {e.account_code} · {e.mode.toLowerCase()}</small></>],
      ['Change', e => <>{e.state_from ? <small>{e.state_from.toLowerCase()} → </small> : null}{statePill(e.state_to)}</>], ['By', e => e.actor], ['Detail', e => <small className="st-detail">{JSON.stringify(e.detail)}</small>]]}
      rows={data?.items ?? []} loading={!data} empty="No order events match." />
    <p className="cfg-note">Order events are append-only (the database refuses changes). Settings, limits, kill switches, partitions, copy links, releases and break decisions are in Setup › Audit log.</p></section>;
}

function Exports() {
  const [d, setD] = useState(30);
  const items: [string, string, string][] = [['fills', 'Fills', 'Every fill with arrival price, slippage, latency, broker deal'], ['orders', 'Orders', 'Every order with its state'], ['trades', 'Trade journal', 'Round trips'],
    ['events', 'Order audit trail', 'Every order state change'], ['breaks', 'Reconciliation breaks', 'Open and closed'], ['tca', 'TCA', 'By account'], ['attribution', 'Attribution', 'By strategy']];
  return <section className="intel">
    <div className="intel-bar"><select aria-label="Export period" value={d} onChange={e => setD(Number(e.target.value))}>{days(d)}</select></div>
    <Table cols={[['Report', r => <b>{r[1]}</b>], ['Contains', r => r[2]], ['', r => <a className="link" href={`/api/trading/posttrade/export/${r[0]}.csv?days=${d}`}>Download CSV</a>]]} rows={items as unknown as Row[]} empty="" rowKey={r => r[0]} />
    <p className="cfg-note">Exact decimals and ISO times (UTC). Daily statements: Work › Statements.</p></section>;
}

export function PostTradeView() {
  const sections: Section[] = [
    { id: 'overview', label: 'Dashboard', group: 'Overview', hint: 'Open breaks, unknown orders, today\'s fills and each account\'s last reconciliation.', render: ctx => <PtOverview ctx={ctx} /> },
    { id: 'breaks', label: 'Breaks', group: 'Work', hint: 'Every difference between COREI and the broker, and what to do about it.', render: ctx => <Breaks ctx={ctx} /> },
    { id: 'journal', label: 'Trade journal', group: 'Work', hint: 'Round trips with entry, exit, P&L, costs and how far the price went for and against.', render: () => <Journal /> },
    { id: 'statements', label: 'Statements', group: 'Work', hint: 'Per account and day: fills, turnover, P&L, costs, COREI and broker equity.', render: () => <Statements /> },
    { id: 'tca', label: 'Execution quality', group: 'Monitor', hint: 'Slippage against the arrival price, latency, fill and refusal rates, commission — by any dimension.', render: () => <Tca /> },
    { id: 'cash', label: 'Cash ledger', group: 'Work', hint: 'The cash check: anchor, broker money rows, movements you record, and re-anchoring on a verified balance.', render: ctx => <CashLedger ctx={ctx} /> },
    { id: 'broker', label: 'Broker book', group: 'Monitor', hint: 'What the broker holds: money, positions, working orders and deals.', render: ctx => <BrokerBook ctx={ctx} /> },
    { id: 'runs', label: 'Reconciliation runs', group: 'Monitor', hint: 'Every run, what it checked and what it found.', render: () => <Runs /> },
    { id: 'audit', label: 'Order audit trail', group: 'Monitor', hint: 'Every order event, searchable by order, tag, state, person or account.', render: () => <AuditTrail /> },
    { id: 'exports', label: 'Exports', group: 'Configure', hint: 'CSV of every post-trade report.', render: () => <Exports /> },
    { id: 'formulas', label: 'Calculations & formulas', group: 'Configure', hint: 'Reconciliation, TCA slippage in bp and money, fill and refusal rates, latency and the trade journal.', render: () => <Formulas stage="Post-trade" /> },
    { id: 'graphs', label: 'Calculation graphs', group: 'Configure', hint: 'Post-trade measures as graphs.', render: ctx => <GraphWorkbench ctx={ctx} purposes={['MEASURE']} /> },
  ];
  return <StageShell view="Post-trade" sections={sections} defaultSection="overview" />;
}

export { statePill };
