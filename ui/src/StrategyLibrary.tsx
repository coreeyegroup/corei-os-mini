/**
 * Strategy library (0.71.0, Stage 4 · Strategy intelligence): every strategy formula the platform knows, searchable,
 * explained, tried on a live instrument and turned into a signal or a draft strategy in one step.
 *
 * Why it exists: the desk works with a hundred professional strategies today and will add a thousand more; finding the
 * right one, understanding exactly what it computes, and putting it to work must stay simple at that scale.
 * Purpose: the workflow strip (library → signal → strategy → backtest → paper → approval → live), filters (search,
 * family, role, market, data status), the numbered list, and per formula its equation, value range and how to read it,
 * parameters with their allowed ranges, the data it needs, a try-it on any instrument (the server computes it with the
 * same code the strategies run, through trading/chart/data), and actions: add it to the signal library, or create a
 * draft strategy (SIGNAL_BLEND of this one formula) to backtest and approve.
 * Must never: compute a formula itself, place an order, or approve anything (a new strategy is a draft version).
 * Dependencies: Configuration (api, Field), StageShell, SignalLibrary (SourcePick, TfPick, MiniSpark), nav (goto).
 * Consumers: TradingViews (StrategiesView). Architectural position: UI, Stage 4.
 */
import { useMemo, useState, type FormEvent } from 'react';
import { api, Field } from './Configuration';
import { Kpis, Msg, pill, useData, type Ctx, type Row } from './StageShell';
import { MiniSpark, SourcePick, TfPick } from './SignalLibrary';
import { goto, openStrategyVersion } from './nav';

const ROLE_HELP: Record<string, string> = {
  SIGNAL: 'gives a direction: −100 strong short … +100 strong long; can drive a strategy',
  FILTER: 'gives a regime: +100 trend / expansion / risk-on, −100 range / compression / risk-off; gates a strategy',
  SIZING: 'gives how much to trade (in its outputs); used for position size',
  PORTFOLIO: 'gives a weight across several instruments',
  STRUCTURE: 'prices an options structure; the score says how favourable conditions are',
};
const DATA_HELP: Record<string, string> = {
  bars: 'price bars', volume: 'volume (tick volume in FX)', intraday: 'intraday bars', second: 'a second symbol (pair, benchmark, VIX)',
  third: 'a third symbol', universe: 'a set of instruments', rates: 'interest rates', macro: 'macro data (real exchange rate)',
  funding: 'crypto funding rates', depth: 'order-book depth', options: 'the option chain (OI, IV, Greeks)', oi: 'futures open interest',
};
const FLOW: [string, string, () => void][] = [
  ['1 Library', 'pick and try a formula', () => undefined],
  ['2 Build', 'rules and revisions', () => goto('Strategy Studio', 'templates')],
  ['3 Backtest', 'test one version', () => goto('Strategies', 'backtest')],
  ['4 Research', 'compare candidates', () => goto('Strategies', 'research')],
  ['5 Approve', 'version evidence', () => goto('Configuration', 'strategies')],
  ['6 Deploy', 'paper and broker proposals', () => goto('Configuration', 'deployments')],
  ['7 Monitor', 'running deployments', () => goto('Strategies', 'runtime')],
];

export function StrategyLibrary({ ctx }: { ctx: Ctx }) {
  const [cat, error] = useData<Row>('trading/signal-library/catalogue', 0);
  const all: Row[] = cat?.items ?? [];
  const [q, setQ] = useState(''), [family, setFamily] = useState(''), [role, setRole] = useState(''), [market, setMarket] = useState(''), [status, setStatus] = useState('');
  const [open, setOpen] = useState<string | null>(null);
  const shown = all.filter(x => (!q || `${x.no} ${x.kind} ${x.label} ${x.equation} ${x.reading}`.toLowerCase().includes(q.toLowerCase()))
    && (!family || x.family === family) && (!role || x.role === role) && (!market || x.markets.includes(market)) && (!status || x.status === status));
  const fams = [...new Set(all.map(x => x.family))];
  const count = (f: (x: Row) => boolean) => all.filter(f).length;
  const sel = all.find(x => x.kind === open);
  return <section className="intel">
    <Msg error={error} />
    <nav className="sl-flow" aria-label="Strategy workflow">{FLOW.map(([t, d, go], i) =>
      <button key={t} type="button" className={i === 0 ? 'on' : ''} onClick={go}><b>{t}</b><small>{d}</small></button>)}</nav>
    <Kpis items={[['Formulas', all.length], ['Ready now', count(x => x.status === 'READY'), 'run on the bars and volume already collected'],
      ['Need more data', count(x => x.status === 'NEEDS_DATA'), 'research on the chart with the data; strategies once it is collected'],
      ['Signals', count(x => x.role === 'SIGNAL')], ['Filters', count(x => x.role === 'FILTER')], ['Sizing, portfolio, options', count(x => !['SIGNAL', 'FILTER'].includes(x.role))]]} />
    <div className="intel-bar" aria-label="Filter the library">
      <input aria-label="Search strategies" placeholder={`Search ${all.length} strategies…`} value={q} onChange={e => setQ(e.target.value)} />
      <select aria-label="Family" value={family} onChange={e => setFamily(e.target.value)}><option value="">Every family</option>{fams.map(f => <option key={f}>{f}</option>)}</select>
      <select aria-label="Role" value={role} onChange={e => setRole(e.target.value)}><option value="">Every role</option>{Object.keys(ROLE_HELP).map(r => <option key={r}>{r}</option>)}</select>
      <select aria-label="Market" value={market} onChange={e => setMarket(e.target.value)}><option value="">Every market</option>{['FX', 'Idx', 'Eq', 'F&O', 'Cmd', 'Crypto'].map(m => <option key={m}>{m}</option>)}</select>
      <select aria-label="Data status" value={status} onChange={e => setStatus(e.target.value)}><option value="">Any data</option><option value="READY">Ready now</option><option value="NEEDS_DATA">Needs more data</option></select>
      <small className="cfg-note">{shown.length} shown</small>
    </div>
    <div className={sel ? 'sl-split' : ''}>
      <div className="cfg-scroll"><table className="cfg-table compact intel-table" aria-label="Strategy library"><thead><tr><th>#</th><th>Strategy</th><th>Family</th><th>Role</th><th>Markets</th><th>Data</th></tr></thead><tbody>
        {shown.map(x => <tr key={x.kind} className={`rl-click ${open === x.kind ? 'sl-on' : ''}`} onClick={() => setOpen(open === x.kind ? null : x.kind)}>
          <td>{x.no}</td><td><b>{x.label}</b><br /><code>{x.kind}</code>{x.core ? <small className="cfg-note"> · core</small> : null}</td><td><small>{x.family}</small></td>
          <td><small>{x.role.toLowerCase()}</small></td><td><small>{x.markets.join(' ')}</small></td>
          <td>{x.status === 'READY' ? pill('ready', 'ok') : <span title={x.needs.map((d: string) => DATA_HELP[d] ?? d).join(', ')}>{pill(`needs ${x.needs.join(', ')}`, 'warn')}</span>}</td></tr>)}
        {cat && !shown.length && <tr><td colSpan={6} className="cfg-note">Nothing matches.</td></tr>}</tbody></table></div>
      {sel && <StrategyDetail key={sel.kind} x={sel} ctx={ctx} close={() => setOpen(null)} />}
    </div>
    <details className="sl-howto"><summary>How to add more strategies (1,000+)</summary>
      <ol>
        <li><b>As code</b> (for new maths): add one function with its description to a family file in <code>backend/src/corei_os_mini/trading/strategy_lib/</code> (or a new file there). It is found automatically, appears here, on the signal board, in strategies, backtests and the chart, and the contract test checks it (range, determinism, no look-ahead, data) with no test to write.</li>
        <li><b>As a calculation graph</b> (no code): Signals › Signal graphs or Strategies › Calculation graphs; draft, check on stored bars, approve.</li>
        <li><b>As a recipe</b> of existing formulas: a strategy version with SIGNAL_BLEND (weights, entry and exit, and filter gates).</li>
      </ol>
      <p className="cfg-note">A formula's maths never changes under the same code (it would change every strategy using it): a new version gets a new code. See docs/STRATEGY_LIBRARY.md.</p>
    </details>
  </section>;
}

function StrategyDetail({ x, ctx, close }: { x: Row; ctx: Ctx; close: () => void }) {
  const [src, setSrc] = useState(''), [tf, setTf] = useState('H1'), [second, setSecond] = useState(''), [third, setThird] = useState('');
  const [params, setParams] = useState<Row>({});
  const [act, setAct] = useState<'' | 'signal' | 'strategy'>(''), [form, setForm] = useState<Row>({}), [msg, setMsg] = useState(''), [err, setErr] = useState('');
  const [created, setCreated] = useState<{code: string; version: string} | null>(null);
  const [account, symbol] = src.split('|');
  const spec = useMemo(() => JSON.stringify([{ id: 'x', kind: x.kind, params: Object.fromEntries(Object.entries(params).filter(([, v]) => v !== '' && v != null).map(([k, v]) => [k, Number(v)])),
    ...(second ? { second } : {}), ...(third ? { third } : {}) }]), [x.kind, params, second, third]);
  const path = account && symbol ? `trading/chart/data?${new URLSearchParams({ account_id: account, symbol, timeframe: tf, count: '400', studies: spec })}` : null;
  const [data, dataErr] = useData<Row>(path, 60_000);
  const st = data?.studies?.[0];
  const last = st ? st.score.findLastIndex((v: number | null) => v != null) : -1;
  const linked = x.data.includes('second') || x.data.includes('third');
  const usable = x.status === 'READY' && x.role === 'SIGNAL';
  const add = async (e: FormEvent) => {
    e.preventDefault(); setErr(''); setMsg('');
    const parameters = Object.fromEntries(Object.entries(params).filter(([, v]) => v !== '' && v != null).map(([k, v]) => [k, Number(v)]));
    try {
      if (act === 'signal') {
        await api('trading/signal-library/definitions', 'POST', { code: form.code, name: form.name, kind: x.kind, parameters, threshold: Number(form.threshold ?? 20), reason: form.reason });
        setMsg(`${form.code} is in the signal library: it is scored on the live board for every collected instrument.`);
      } else {
        const s = await api('config/strategies', 'POST', { code: form.code, name: form.name });
        const v = await api(`config/strategies/${s.id}/versions`, 'POST', { algorithm: 'SIGNAL_BLEND', notes: `From the strategy library: ${x.no}. ${x.label}`,
          parameters: { timeframe: form.timeframe ?? 'H1', components: [{ kind: x.kind, parameters, weight: 1 }], entry: Number(form.entry ?? 40), exit: Number(form.exit ?? 10) } });
        setCreated({ code: s.code, version: v.id });
        setMsg(`Strategy ${s.code} created with draft version${v.number ? ` ${v.number}` : ''}: backtest it (Strategies › Backtest), then approve it in Setup › Strategies.`);
      }
      setAct('');
    } catch (y) { setErr((y as Error).message); }
  };
  const start = (a: 'signal' | 'strategy') => { setAct(a); setMsg(''); setErr('');
    setForm({ code: (a === 'signal' ? x.kind : `LIB_${x.kind}`).slice(0, 40), name: x.label, threshold: 20, timeframe: tf, entry: 40, exit: 10, reason: '' }); };
  return <aside className="sl-detail" aria-label={`${x.label} details`}>
    <header><b>{x.no}. {x.label}</b> <code>{x.kind}</code><button type="button" className="link" onClick={close}>close</button></header>
    <p><small>{x.family} · {x.role.toLowerCase()}: {ROLE_HELP[x.role]} · markets {x.markets.join(', ')} · horizon {x.horizon}</small></p>
    <h4>Equation</h4><code className="sig-eq">{x.equation}</code>
    <h4>Range → reading</h4><p><b>{x.range}</b> — {x.reading}</p>
    <h4>Parameters</h4>
    <table className="cfg-table compact"><thead><tr><th>Name</th><th>Default</th><th>Allowed</th><th>Try</th></tr></thead><tbody>
      {Object.entries(x.defaults).map(([k, d]) => <tr key={k}><td>{k}</td><td>{String(d)}</td><td><small>{x.ranges?.[k]?.join(' … ')}</small></td>
        <td><input aria-label={`${x.kind} ${k}`} inputMode="decimal" placeholder={String(d)} value={params[k] ?? ''} onChange={e => setParams({ ...params, [k]: e.target.value })} /></td></tr>)}
      {!Object.keys(x.defaults).length && <tr><td colSpan={4} className="cfg-note">No parameters.</td></tr>}</tbody></table>
    <h4>Data</h4><p><small>{x.data.map((d: string) => DATA_HELP[d] ?? d).join(' · ')}{x.status !== 'READY' ? ` — not collected yet: ${x.needs.map((d: string) => DATA_HELP[d] ?? d).join(', ')}` : ''}</small></p>
    <h4>Try it</h4>
    <div className="intel-bar"><SourcePick value={src} change={setSrc} label={`${x.kind} instrument`} /><TfPick value={tf} change={setTf} label={`${x.kind} timeframe`} />
      {linked && <input aria-label="Second symbol" placeholder="second symbol (same account)" value={second} onChange={e => setSecond(e.target.value.toUpperCase())} />}
      {x.data.includes('third') && <input aria-label="Third symbol" placeholder="third symbol" value={third} onChange={e => setThird(e.target.value.toUpperCase())} />}</div>
    <Msg error={dataErr} />
    {st && (last < 0 ? <p className="cfg-note">{st.needs?.length ? `No score: it needs ${st.needs.map((d: string) => DATA_HELP[d] ?? d).join(', ')}.` : 'Not enough bars yet for its look-back.'}</p>
      : <div className="sl-try"><p>Last closed bar: <b className={st.score[last] > 0 ? 'up' : st.score[last] < 0 ? 'down' : ''}>{st.score[last] > 0 ? '+' : ''}{st.score[last]}</b>
        {x.role === 'SIGNAL' ? ` → ${st.score[last] >= 20 ? 'LONG' : st.score[last] <= -20 ? 'SHORT' : 'FLAT'} at threshold 20` : ''}</p>
        <MiniSpark values={st.score.slice(-120)} threshold={x.role === 'SIGNAL' ? 20 : undefined} />
        <p><small>{st.lines.map((l: Row) => `${l.name} ${l.values[last] ?? '–'}`).join(' · ')}</small></p>
        <p className="cfg-note">Computed on the server with the same code the strategies run; open My workspaces › chart to see it on the bars.</p></div>)}
    {(ctx.canOps || ctx.canRisk) && <div className="intel-bar">
      <button type="button" disabled={!usable} title={usable ? '' : x.status !== 'READY' ? 'needs data the platform does not collect yet' : 'only SIGNAL formulas give a direction for the signal board'} onClick={() => start('signal')}>Add to the signal library</button>
      <button type="button" className="primary" disabled={!usable} title={usable ? '' : x.status !== 'READY' ? 'needs data the platform does not collect yet' : 'only SIGNAL formulas drive a strategy; filters gate one'} onClick={() => start('strategy')}>Create a draft strategy</button></div>}
    {act && <form className="cfg-form" onSubmit={add}>
      <Field label="Code"><input aria-label="New code" required pattern="[A-Z0-9_]{2,40}" value={form.code} onChange={e => setForm({ ...form, code: e.target.value.toUpperCase() })} /></Field>
      <Field label="Name"><input aria-label="New name" required minLength={2} value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} /></Field>
      {act === 'signal' ? <>
        <Field label="Threshold"><input aria-label="Signal threshold" type="number" min={1} max={99} value={form.threshold} onChange={e => setForm({ ...form, threshold: e.target.value })} /></Field>
        <Field label="Reason"><input aria-label="Signal reason" required minLength={5} value={form.reason} onChange={e => setForm({ ...form, reason: e.target.value })} /></Field></>
        : <>
          <Field label="Timeframe"><TfPick value={form.timeframe} change={v => setForm({ ...form, timeframe: v })} label="Strategy timeframe" /></Field>
          <Field label="Entry ≥"><input aria-label="Strategy entry" type="number" min={1} max={100} value={form.entry} onChange={e => setForm({ ...form, entry: e.target.value })} /></Field>
          <Field label="Exit <"><input aria-label="Strategy exit" type="number" min={0} max={99} value={form.exit} onChange={e => setForm({ ...form, exit: e.target.value })} /></Field></>}
      <div className="cfg-actions"><button className="primary">{act === 'signal' ? 'Add signal' : 'Create draft'}</button><button type="button" onClick={() => setAct('')}>Cancel</button></div>
    </form>}
    <Msg error={err} notice={msg} />
    {created && <button onClick={() => openStrategyVersion('backtest', created.code, created.version)}>Backtest {created.code}</button>}
  </aside>;
}
