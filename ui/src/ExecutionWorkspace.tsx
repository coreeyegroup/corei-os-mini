/*
 * Execution intelligence workspace (0.78.0): the template that goes from the chart to one execution decision.
 *
 * Why it exists: market state, signals and strategies were each on their own screen, and nothing combined them into the
 * call a trader acts on (BUY / SELL / WAIT, entry, stop, targets, support and resistance) with the odds behind it.
 * Purpose: one page, top to bottom — 1 Graphs (the workspace chart; the plan can be drawn on it) · 2 Market data (the
 * instrument and the broker source) · 3.1 Market intelligence (state per timeframe, chosen timeframes) · 3.2 Signal
 * intelligence (choose any signals; their score per timeframe) · 3.3 Strategy (choose any approved strategies) ·
 * 4 Execution intelligence (the recipe that fuses 3.1–3.3: method, weights, gates, levels, an editable formula in the
 * safe expression language, stored profiles with versions; Evaluate shows the decision, each input's contribution,
 * the plan, the levels and the measured odds).
 * Must never: place, size or approve an order (the result says so and points to a desk), run code in the browser
 * (formulas are checked and run by the server's safe language), or drop the user's selection on refresh (it is part of
 * the saved workspace).
 * Dependencies: Configuration (api), StageShell (useData), WorkspaceChart, NextStep. Consumer: MyWorkspaces.
 * Architectural position: UI over /api/trading/ei/* (trading/execution_intel.py) and existing read endpoints.
 */
import { useEffect, useMemo, useState } from 'react';
import { api } from './Configuration';
import { useData, type Row } from './StageShell';
import WorkspaceChart, { defaultChart, type ChartSettings, type Drawing } from './WorkspaceChart';
import { NextStep } from './NextStep';
import { goto } from './nav';
import ExecutePanel from './ExecutePanel';
import { splitSource } from './source';

const TFS = ['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'];
export type Recipe = Record<string, any>;
export type EiSelection = { profile_id?: string | null; recipe?: Recipe | null; mi_timeframes?: string[] };
type W = { account: string | null; instrument: string | null; source: string | null; symbol: string; timeframe: string; chart?: ChartSettings | null; ei?: EiSelection | null };

const DEFAULT: Recipe = { timeframe: 'H1', use_regime: true, use_htf: true, signals: [], strategies: [], library_signals: [], library_strategies: [], method: 'WEIGHTED', formula: '', weight_mi: '1', weight_si: '1',
  weight_st: '1', vote_threshold: 20, min_score: 30, min_agreement: 0, min_probability: 0, min_rr: '0', entry: 'MARKET', stop: 'STRUCTURE', stop_atr: '1.5',
  target: 'LEVELS', target_r: '2', pivot_bars: 3, level_lookback: 300, horizon_bars: 20, min_samples: 30,
  cost_basis: 'FIXED_TICKS', cost_ticks: 0 };
const clean = (r: Recipe) => ({ ...r, formula: r.method === 'FORMULA' ? r.formula : (r.formula || null) || null });
const tone = (d?: string) => d === 'BUY' ? 'ei-buy' : d === 'SELL' ? 'ei-sell' : 'ei-wait';

function Multi({ label, items, value, onChange, note, max = 30 }: { label: string; items: [string, string, string?][]; value: string[]; onChange: (v: string[]) => void; note?: string; max?: number }) {
  const [q, setQ] = useState('');
  const shown = items.filter(([id, l]) => !q || (id + l).toLowerCase().includes(q.toLowerCase()));
  return <div className="ei-multi"><div className="ei-multi-head"><b>{label}</b> <small>{value.length} chosen{note ? ` · ${note}` : ''}</small>
    <input aria-label={`Search ${label}`} placeholder="Search" value={q} onChange={e => setQ(e.target.value)} />
    <button type="button" onClick={() => onChange([...new Set([...value, ...shown.filter(x => !x[2]).map(x => x[0])])].slice(0, max))}>All shown</button>
    <button type="button" onClick={() => onChange([])}>None</button></div>
    <div className="ei-multi-list">{shown.map(([id, l, off]) => <label key={id} title={off || l} className={off ? 'off' : undefined}>
      <input type="checkbox" disabled={!!off && !value.includes(id)} checked={value.includes(id)} onChange={() => onChange(value.includes(id) ? value.filter(x => x !== id) : [...value, id].slice(0, max))} />
      <span>{id}</span> <small>{off || l}</small></label>)}{!shown.length && <small className="cfg-note">Nothing matches.</small>}</div></div>;
}

function Spark({ points }: { points: { score: number | null }[] }) {
  const xs = points.map(p => p.score);
  if (xs.filter(v => v != null).length < 2) return null;
  const w = 300, h = 60, step = w / Math.max(1, xs.length - 1), y = (v: number) => h / 2 - (v / 100) * (h / 2 - 2);
  const d = xs.map((v, i) => v == null ? '' : `${i && xs[i - 1] != null ? 'L' : 'M'}${(i * step).toFixed(1)},${y(v).toFixed(1)}`).join('');
  return <svg className="ei-spark" viewBox={`0 0 ${w} ${h}`} role="img" aria-label="Fused score, last bars"><line x1="0" x2={w} y1={h / 2} y2={h / 2} /><path d={d} /></svg>;
}

export default function ExecutionWorkspace({ w, patch, locked }: { w: W; patch: (v: Partial<W>) => void; locked?: boolean }) {
  const sel: EiSelection = w.ei ?? {};
  const recipe: Recipe = { ...DEFAULT, ...(sel.recipe ?? {}) };
  const setSel = (v: Partial<EiSelection>) => patch({ ei: { ...sel, ...v } });
  const setRecipe = (v: Recipe) => setSel({ recipe: { ...recipe, ...v } });
  const miTfs = sel.mi_timeframes ?? ['M15', 'H1', 'H4', 'D1'];
  const [instruments] = useData<Row>('intel/instruments', 0);
  const [sources] = useData<Row>(w.instrument ? `intel/sources/${w.instrument}` : null, 30_000, [w.instrument]);
  const account = w.source ?? w.account, symbol = w.symbol;
  const [intel, intelErr] = useData<Row>(account && symbol ? `intel/instrument/${account}/${encodeURIComponent(symbol)}?timeframe=${recipe.timeframe}&limit=10` : null, 30_000, [account, symbol, recipe.timeframe]);
  const [defs] = useData<Row>('trading/signal-library/definitions', 0);
  const [matrix] = useData<Row>(account && symbol ? `trading/signal-library/instrument?account_id=${account}&symbol=${encodeURIComponent(symbol)}` : null, 30_000, [account, symbol]);
  const [strats] = useData<Row>('config/strategies', 0);
  const [lib] = useData<Row>('trading/signal-library/catalogue', 0);   // 0.78.1: all strategy-library formulas, straight in
  const [catalogue] = useData<Row>('trading/ei/catalogue', 0);
  const [profiles, , reloadProfiles] = useData<Row>('trading/ei/profiles', 0);
  const [result, setResult] = useState<Row | null>(null), [busy, setBusy] = useState(''), [error, setError] = useState(''), [notice, setNotice] = useState('');
  const [exec, setExec] = useState(false);   // 0.79.0: the plan's order ticket, inline
  const [check, setCheck] = useState(''), [save, setSave] = useState({ code: '', name: '', reason: '' });
  useEffect(() => { setResult(null); setExec(false); }, [account, symbol]);
  const profile = (profiles?.items ?? []).find((p: Row) => p.id === sel.profile_id);
  const run = async (key: string, fn: () => Promise<void>) => { setBusy(key); setError(''); setNotice(''); try { await fn(); } catch (e) { setError((e as Error).message); } finally { setBusy(''); } };
  const evaluate = () => run('eval', async () => {
    setResult(await api('trading/ei/evaluate', 'POST', { account_id: account, symbol, instrument_id: w.instrument, profile: clean(recipe) }));
  });
  const checkFormula = () => run('check', async () => {
    const r = await api('trading/ei/check', 'POST', clean(recipe));
    setCheck(r.uses?.length ? `Formula OK · uses ${r.uses.join(', ')}${r.lookback ? ` · looks back ${r.lookback} bar(s)` : ''}` : 'Recipe OK');
  });
  const saveProfile = (asNew: boolean) => run('save', async () => {
    const body = { code: asNew ? save.code : profile.code, name: asNew ? save.name : profile.name, profile: clean(recipe), reason: save.reason, version: asNew ? undefined : profile.version };
    const out = asNew ? await api('trading/ei/profiles', 'POST', body) : await api(`trading/ei/profiles/${profile.id}`, 'PUT', body);
    setSel({ profile_id: out.id }); setNotice(`Saved ${out.code} version ${out.version}. Save the workspace to keep this selection.`); setSave({ code: '', name: '', reason: '' }); reloadProfiles();
  });
  const drawPlan = () => {
    if (!result) return;
    const chart = w.chart ?? defaultChart(account, symbol, recipe.timeframe);
    const t = Date.parse(result.bar_time) / 1000;
    const line = (p: string | number | null | undefined, colour: string, text: string): Drawing[] => p == null ? [] : [{ id: `ei-${text}-${p}`, type: 'hline', points: [{ t, p: String(p) }], colour, text }];
    const pl = result.plan ?? {};
    const lines = [...line(pl.entry, '#64b5ed', 'Entry'), ...line(pl.stop, '#e5534b', 'Stop'), ...line(pl.target1, '#3fb950', 'T1'), ...line(pl.target2, '#3fb950', 'T2'),
      ...(result.levels?.resistances ?? []).slice(0, 3).flatMap((z: Row, i: number) => line(z.price, '#c98a00', `R${i + 1}`)),
      ...(result.levels?.supports ?? []).slice(0, 3).flatMap((z: Row, i: number) => line(z.price, '#8b949e', `S${i + 1}`))];
    const [first, ...rest] = chart.charts;
    patch({ chart: { ...chart, visible: true, charts: [{ ...first, account, symbol, timeframe: recipe.timeframe, drawings: [...first.drawings.filter(d => !d.id.startsWith('ei-')), ...lines] }, ...rest] } });
    setNotice('Plan drawn on the chart (entry, stop, targets, nearest support and resistance). Save the workspace to keep it.');
  };
  const sigItems: [string, string, string?][] = (defs?.items ?? []).filter((d: Row) => (d.status ?? 'ACTIVE') === 'ACTIVE').map((d: Row) => [d.code, d.name ?? d.kind]);
  const stItems: [string, string, string?][] = (strats?.items ?? []).filter((s: Row) => s.status !== 'RETIRED').map((s: Row) =>
    [s.code, `${s.name}${s.latest_approved ? ` · v${s.latest_approved}` : ''}${s.applies_to?.length ? ` · runs on ${s.applies_to.join(', ')}` : ''}`, s.latest_approved ? undefined : 'no approved version (approve one in Strategies)']);
  // Every library formula is listed; only buy/sell formulas on collected data can be ticked, the rest say why.
  const libItems: [string, string, string?][] = (lib?.items ?? []).map((x: Row) => [x.kind, `${x.no}. ${x.label} · ${x.family}`,
    x.role !== 'SIGNAL' ? `${String(x.role).toLowerCase()} formula: used inside a strategy, not buy/sell on its own` : x.status !== 'READY' ? `needs ${(x.needs ?? []).join(', ')} data` : undefined]);
  const libReady = libItems.filter(x => !x[2]).length;
  const snaps: Row[] = (intel?.snapshots ?? []).filter((s: Row) => miTfs.includes(s.timeframe));
  const cells = matrix?.cells ?? {};
  const shownSignals = recipe.signals.length ? recipe.signals : [];
  const ready = !!(account && symbol);
  const next = !w.instrument ? 'Choose an instrument in 2 · Market data.' : !ready ? 'Choose the broker source for it in 2 · Market data.'
    : !recipe.signals.length && !recipe.strategies.length && !recipe.library_signals.length && !recipe.library_strategies.length ? 'Optional: choose signals (3.2) and strategies (3.3) to add their votes — market state alone also works.'
    : !result ? 'Press Evaluate in 4 · Execution intelligence.' : '';
  const names = useMemo(() => [...Object.keys(catalogue?.inputs ?? {}), ...recipe.signals.map((c: string) => 'si_' + c.toLowerCase()), ...recipe.strategies.map((c: string) => 'st_' + c.toLowerCase()),
    ...recipe.library_signals.map((c: string) => 'si_lib_' + c.toLowerCase()), ...recipe.library_strategies.map((c: string) => 'st_lib_' + c.toLowerCase())],
    [catalogue, recipe.signals, recipe.strategies, recipe.library_signals, recipe.library_strategies]);
  const num = (k: string, label: string, min = 0, max = 100) => <label>{label} <input type="number" min={min} max={max} value={recipe[k]} onChange={e => setRecipe({ [k]: Number(e.target.value) })} /></label>;
  const dec = (k: string, label: string) => <label>{label} <input inputMode="decimal" pattern="\d+(\.\d{1,6})?" value={recipe[k]} onChange={e => setRecipe({ [k]: e.target.value })} /></label>;
  const pick = (k: string, label: string, opts: [string, string][]) => <label>{label} <select aria-label={label} value={recipe[k]} onChange={e => setRecipe({ [k]: e.target.value })}>{opts.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>;

  return <fieldset className="ei" disabled={locked}>
    {next ? <NextStep text={next} /> : null}
    {/* 1 · Graphs */}
    <section className="ei-block" aria-label="1 Graphs"><h3>1 · Graphs</h3>
      <WorkspaceChart value={w.chart ?? defaultChart(account, symbol, recipe.timeframe)} onChange={chart => patch({ chart })} disabled={locked} />
      {result && <button type="button" onClick={drawPlan}>Draw the plan on the chart</button>}
    </section>

    {/* 2 · Market data */}
    <section className="ei-block" aria-label="2 Market data"><h3>2 · Market data · broker and instrument</h3>
      <div className="ei-row">
        <label>Instrument <select aria-label="EI instrument" value={w.instrument ?? ''} onChange={e => patch({ instrument: e.target.value || null, source: null, account: null, symbol: '' })}>
          <option value="">Choose…</option>{(instruments?.items ?? []).map((i: Row) => <option key={i.id} value={i.id}>{i.symbol} · {i.name} ({i.sources} source{i.sources === 1 ? '' : 's'})</option>)}</select></label>
        <label>Broker source <select aria-label="EI source" value={account && symbol ? `${account}|${symbol}` : ''} disabled={!w.instrument}
          onChange={e => { const [a, s] = splitSource(e.target.value); patch({ source: a || null, account: a || null, symbol: s ?? '' }); }}>
          <option value="">Choose…</option>{(sources?.sources ?? []).map((s: Row) => <option key={`${s.account_id}|${s.broker_symbol}`} value={`${s.account_id}|${s.broker_symbol}`}>
            {s.account_code} · {s.broker_symbol}{s.provider_name ? ` · ${s.provider_name}` : ''}</option>)}</select></label>
        <label>Decision timeframe <select aria-label="EI timeframe" value={recipe.timeframe} onChange={e => setRecipe({ timeframe: e.target.value })}>{TFS.map(t => <option key={t}>{t}</option>)}</select></label>
      </div>
      {w.instrument && !(sources?.sources ?? []).length && <NextStep text="No source collects this instrument yet." action="Open collection plans" onAction={() => goto('Market data', 'plans')} />}
    </section>

    <div className="ei-three">
      {/* 3.1 · Market intelligence */}
      <section className="ei-block" aria-label="3.1 Market intelligence"><h3>3.1 · Market intelligence</h3>
        <div className="ei-row">{TFS.map(t => <label key={t} className="ei-chip"><input type="checkbox" checked={miTfs.includes(t)}
          onChange={() => setSel({ mi_timeframes: miTfs.includes(t) ? miTfs.filter(x => x !== t) : TFS.filter(x => x === t || miTfs.includes(x)) })} />{t}</label>)}</div>
        <div className="ei-row"><label className="ei-chip"><input type="checkbox" checked={recipe.use_regime} onChange={e => setRecipe({ use_regime: e.target.checked })} />Use market state</label>
          <label className="ei-chip"><input type="checkbox" checked={recipe.use_htf} onChange={e => setRecipe({ use_htf: e.target.checked })} />Use higher-timeframe trend</label></div>
        {!ready ? <small className="cfg-note">Choose market data first.</small> : intelErr && !intel ? <small className="cfg-note">{intelErr}</small> :
          <div className="cfg-scroll"><table className="cfg-table compact" aria-label="Market state per timeframe"><thead><tr><th>TF</th><th>State</th><th>Conf.</th><th>Volatility</th><th>ADX</th><th>RSI</th><th>EMA20 vs 50</th></tr></thead>
            <tbody>{snaps.map((s: Row) => <tr key={s.timeframe}><td>{s.timeframe}</td><td className={s.regime === 'TREND_UP' ? 'ei-buy' : s.regime === 'TREND_DOWN' ? 'ei-sell' : undefined}>{String(s.regime).replace('_', ' ').toLowerCase()}</td>
              <td>{Math.round(100 * (s.confidence ?? 0))}%</td><td>{s.volatility ?? '—'}</td><td>{s.features?.adx14?.toFixed?.(1) ?? '—'}</td><td>{s.features?.rsi14?.toFixed?.(1) ?? '—'}</td>
              <td>{s.features?.ema20 == null ? '—' : s.features.ema20 > s.features.ema50 ? 'above' : 'below'}</td></tr>)}
              {!snaps.length && <tr><td colSpan={7} className="cfg-note">No market state for these timeframes yet.</td></tr>}</tbody></table></div>}
      </section>

      {/* 3.2 · Signal intelligence */}
      <section className="ei-block" aria-label="3.2 Signal intelligence"><h3>3.2 · Signal intelligence</h3>
        <Multi label="Your signals" items={sigItems} value={recipe.signals} onChange={signals => setRecipe({ signals })} note="up to 30" />
        <Multi label="Strategy library · as signals" items={libItems} value={recipe.library_signals} max={100} onChange={library_signals => setRecipe({ library_signals })}
          note={`${libItems.length} formulas, ${libReady} usable now · score from −100 to +100`} />
        {ready && shownSignals.length > 0 && <div className="cfg-scroll"><table className="cfg-table compact" aria-label="Signal scores per timeframe"><thead><tr><th>Signal</th>{(matrix?.timeframes ?? []).map((t: string) => <th key={t}>{t}</th>)}</tr></thead>
          <tbody>{shownSignals.map((c: string) => <tr key={c}><td>{c}</td>{(matrix?.timeframes ?? []).map((t: string) => { const v = cells[c]?.[t]?.score;
            return <td key={t} className={v == null ? undefined : Number(v) >= 20 ? 'ei-buy' : Number(v) <= -20 ? 'ei-sell' : undefined} title={cells[c]?.[t]?.worked}>{v == null ? '—' : Math.round(Number(v))}</td>; })}</tr>)}</tbody></table></div>}
      </section>

      {/* 3.3 · Strategy */}
      <section className="ei-block" aria-label="3.3 Strategy"><h3>3.3 · Strategy</h3>
        <Multi label="Your strategies" items={stItems} value={recipe.strategies} onChange={strategies => setRecipe({ strategies })} note="approved versions" />
        <Multi label="Strategy library · as strategies" items={libItems} value={recipe.library_strategies} max={100} onChange={library_strategies => setRecipe({ library_strategies })}
          note={`${libReady} usable now · long/short/flat with entry 40, exit 10 · research only; a desk still needs an approved version`} />
      </section>
    </div>

    {/* 4 · Execution intelligence */}
    <section className="ei-block ei-core" aria-label="4 Execution intelligence"><h3>4 · Execution intelligence</h3>
      <p className="cfg-note">Combines 3.1, 3.2 and 3.3 into one decision with entry, stop, targets and support/resistance, and replays the same recipe over history to measure how often it worked. It never sends an order.</p>
      <div className="ei-row">
        <label>Profile <select aria-label="EI profile" value={sel.profile_id ?? ''} onChange={e => { const p = (profiles?.items ?? []).find((x: Row) => x.id === e.target.value);
          setSel({ profile_id: p?.id ?? null, recipe: p ? { ...DEFAULT, ...p.profile } : recipe }); }}>
          <option value="">(this workspace's recipe)</option>{(profiles?.items ?? []).map((p: Row) => <option key={p.id} value={p.id}>{p.code} · v{p.version} · {p.name}</option>)}</select></label>
        {pick('method', 'How to combine', [['WEIGHTED', 'Weighted groups'], ['MAJORITY', 'Majority vote'], ['UNANIMOUS', 'All must agree'], ['FORMULA', 'My formula']])}
        {catalogue?.methods && <small className="cfg-note">{catalogue.methods[recipe.method]}</small>}
      </div>
      {recipe.method === 'WEIGHTED' && <div className="ei-row">{dec('weight_mi', 'Weight · market')}{dec('weight_si', 'Weight · signals')}{dec('weight_st', 'Weight · strategies')}</div>}
      {recipe.method === 'FORMULA' && <div className="ei-formula">
        <label>Formula (score −100…+100) <textarea aria-label="EI formula" rows={3} spellCheck={false} value={recipe.formula ?? ''} placeholder={catalogue?.example_formula}
          onChange={e => setRecipe({ formula: e.target.value })} /></label>
        <div className="ei-row"><small>Inputs:</small>{names.map(n => <button type="button" key={n} className="ei-token" title={catalogue?.inputs?.[n] ?? n}
          onClick={() => setRecipe({ formula: `${recipe.formula ?? ''}${recipe.formula ? ' ' : ''}${n}` })}>{n}</button>)}</div>
        <small className="cfg-note">Functions: {Object.keys(catalogue?.functions ?? {}).join(', ')} · and, or, not, comparisons · x[t-1] is one bar ago (the future cannot be written).</small>
        <button type="button" onClick={checkFormula} disabled={!!busy}>Check formula</button>{check && <small role="status" className="cfg-ok"> {check}</small>}
      </div>}
      <details className="ei-adv" open><summary>Gates, entry, stop and targets</summary>
        <div className="ei-row">{num('min_score', 'Min |score|', 1)}{num('vote_threshold', 'Vote at |value| ≥')}{num('min_agreement', 'Min agreement %')}{num('min_probability', 'Min measured hit rate %')}{dec('min_rr', 'Min reward : risk')}</div>
        <div className="ei-row">{pick('entry', 'Entry', [['MARKET', 'Market (last close)'], ['LEVEL', 'At the nearest level (≤ 1 ATR)']])}
          {pick('stop', 'Stop', [['STRUCTURE', 'Beyond support/resistance'], ['ATR', 'ATR multiple']])}{dec('stop_atr', 'Stop ATR ×')}
          {pick('target', 'Targets', [['LEVELS', 'Next resistance/support levels'], ['R', 'R multiples']])}{dec('target_r', 'Target R')}</div>
        <div className="ei-row">{num('pivot_bars', 'Swing confirmation bars', 2, 20)}{num('level_lookback', 'Levels look back (bars)', 50, 3000)}{num('horizon_bars', 'Replay horizon (bars)', 1, 500)}{num('min_samples', 'Min replayed trades', 1, 10000)}</div>
        <div className="ei-row">{pick('cost_basis', 'Replay cost basis', [['FIXED_TICKS', 'Fixed round-trip ticks'], ['ENTRY_SPREAD_PLUS_TICKS', 'Historical entry-bar spread plus ticks']])}
          {num('cost_ticks', recipe.cost_basis === 'ENTRY_SPREAD_PLUS_TICKS' ? 'Commission and slippage (ticks)' : 'Round-trip cost (ticks)', 0, 100000)}</div>
      </details>
      <div className="ei-row">
        <button type="button" className="primary" disabled={!ready || !!busy} onClick={evaluate}>{busy === 'eval' ? 'Evaluating…' : 'Evaluate'}</button>
        <input aria-label="Profile code" placeholder="NEW_PROFILE_CODE" value={save.code} onChange={e => setSave({ ...save, code: e.target.value.toUpperCase().replace(/[^A-Z0-9_]/g, '') })} />
        <input aria-label="Profile name" placeholder="Name" value={save.name} onChange={e => setSave({ ...save, name: e.target.value })} />
        <input aria-label="Profile reason" placeholder="Reason (audit)" value={save.reason} onChange={e => setSave({ ...save, reason: e.target.value })} />
        <button type="button" disabled={!!busy || save.code.length < 2 || !save.name || save.reason.length < 5} onClick={() => saveProfile(true)}>Save as new profile</button>
        {profile && <button type="button" disabled={!!busy || save.reason.length < 5} onClick={() => saveProfile(false)}>Save as {profile.code} v{profile.version + 1}</button>}
      </div>
      {error && <p role="alert" className="cfg-error">{error}</p>}{notice && <p role="status" className="cfg-ok">{notice}</p>}

      {result && <div className="ei-result" aria-label="Execution decision">
        <div className="ei-verdict"><span className={`ei-call ${tone(result.decision)}`}>{result.decision}</span>
          <span>Score <b>{result.score ?? '—'}</b> · agreement <b>{result.agreement}%</b> · {result.symbol} {result.timeframe} · bar {new Date(result.bar_time).toLocaleString()}</span>
          <Spark points={result.score_history ?? []} /></div>
        {result.holds?.length > 0 && <ul className="ei-holds">{result.holds.map((h: string) => <li key={h}>{h}</li>)}</ul>}
        <div className="ei-cols">
          <table className="cfg-table compact" aria-label="Trade plan"><caption>Plan {result.decision === 'WAIT' && result.plan ? `(if ${result.side_considered})` : ''}</caption><tbody>
            {result.plan ? <>{[['Entry', 'entry'], ['Stop loss', 'stop'], ['Target 1', 'target1'], ['Target 2', 'target2']].map(([l, k]) =>
              <tr key={k}><th>{l}</th><td><b>{result.plan[k]}</b></td><td><small>{result.plan[`${k}_from`]}</small></td></tr>)}
              <tr><th>Reward : risk</th><td>{result.plan.rr}</td><td><small>risk {result.plan.risk_atr} ATR</small></td></tr></>
              : <tr><td colSpan={3} className="cfg-note">No ATR yet: levels cannot be placed.</td></tr>}</tbody></table>
          <table className="cfg-table compact" aria-label="Support and resistance"><caption>Support / resistance</caption><tbody>
            {[...(result.levels?.resistances ?? [])].reverse().map((z: Row, i: number, a: Row[]) => <tr key={'r' + i}><th className="ei-sell">R{a.length - i}</th><td>{z.price}</td><td><small>{z.from.join(', ')} · {z.touches}×</small></td></tr>)}
            <tr><th>Now</th><td><b>{result.close}</b></td><td /></tr>
            {(result.levels?.supports ?? []).map((z: Row, i: number) => <tr key={'s' + i}><th className="ei-buy">S{i + 1}</th><td>{z.price}</td><td><small>{z.from.join(', ')} · {z.touches}×</small></td></tr>)}
          </tbody></table>
          <table className="cfg-table compact" aria-label="Measured odds"><caption>Chronological validation replay</caption><tbody>
            <tr><th>Target 1 hit rate</th><td><b>{result.calibration?.now?.probability != null ? result.calibration.now.probability + '%' : '—'}</b>
              {result.calibration?.now?.interval_95 && <small> · 95% interval {result.calibration.now.interval_95.join('–')}%</small>}</td></tr>
            <tr><th>Average R after modeled costs</th><td>{result.calibration?.now?.expected_r ?? '—'}</td></tr>
            <tr><th>Priced trades / attempts</th><td>{result.calibration?.now?.trades ?? '—'} / {result.calibration?.now?.attempts ?? '—'}{result.calibration?.now?.thin ? ' · small sample' : ''}</td></tr>
            <tr><th>Unfilled / missing spread</th><td>{result.calibration?.now?.no_fill ?? '—'} / {result.calibration?.now?.unpriced ?? '—'}</td></tr>
            <tr><td colSpan={2}><small>{result.calibration?.now?.basis}. Each bar rebuilds the plan using information available at the time.
              Market orders use the next open and limit orders wait for their entry level. The stop takes priority when both exits are touched.
              The {result.calibration?.horizon_bars}-bar horizon includes the entry wait. The replay uses target 1 and one position at a time.</small></td></tr>
            <tr><td colSpan={2}><small>{result.calibration?.cost_ticks == null ? 'Cost assumption unavailable'
              : result.calibration.cost_basis === 'ENTRY_SPREAD_PLUS_TICKS'
                ? 'Entry-bar average spread plus ' + result.calibration.cost_ticks + ' ticks'
                : result.calibration.cost_ticks + ' ticks round trip'}. {result.calibration?.validation_start &&
              'Validation starts ' + new Date(result.calibration.validation_start).toLocaleString() + '. '}
              Paper outcomes {result.calibration?.paper_evidence === 'AVAILABLE' ? 'available.' : 'unavailable for this recipe.'}</small></td></tr>
          </tbody></table>
        </div>
        <div className="cfg-scroll"><table className="cfg-table compact" aria-label="Contributions"><caption>What each input says</caption><thead><tr><th>Input</th><th>Group</th><th>Value</th><th>Vote</th><th>Weight</th></tr></thead>
          <tbody>{(result.components ?? []).map((c: Row) => <tr key={c.name}><td title={catalogue?.inputs?.[c.name]}>{c.name}</td><td>{({ mi: 'market', si: 'signal', st: 'strategy' } as Row)[c.group]}</td>
            <td>{c.value ?? '—'}</td><td className={c.vote === 'BUY' ? 'ei-buy' : c.vote === 'SELL' ? 'ei-sell' : undefined}>{c.vote ?? 'warming up'}</td><td>{result.method === 'WEIGHTED' ? c.weight : '—'}</td></tr>)}
            <tr><td colSpan={5}><small>Groups: market {result.groups?.mi ?? '—'} · signals {result.groups?.si ?? '—'} · strategies {result.groups?.st ?? '—'} · market state {String(result.market?.regime).toLowerCase()} ({result.market?.volatility ?? '—'} volatility)</small></td></tr></tbody></table></div>
        {(['bands', 'earlier_bands'] as const).map(key => result.calibration?.[key]?.length > 0 && <details key={key}>
          <summary>{key === 'bands' ? 'Validation slice by side and score band' : 'Earlier slice by side and score band'}</summary>
          <table className="cfg-table compact"><thead><tr><th>Side</th><th>|Score|</th><th>Trades / attempts</th><th>Target 1 hit rate</th><th>Average R</th></tr></thead>
            <tbody>{result.calibration[key].map((b: Row) => <tr key={b.side + b.band}><td>{b.side}</td><td>{b.band}</td><td>{b.trades} / {b.attempts}</td>
              <td>{b.hit_rate == null ? '—' : b.hit_rate + '%'}</td><td>{b.avg_r ?? '—'}</td></tr>)}</tbody></table></details>)}
        {result.notes?.map((n: string) => <p key={n} className="cfg-note">{n}</p>)}
        <NextStep tone={result.decision === 'WAIT' ? 'wait' : 'todo'} text={result.decision === 'WAIT' ? 'No trade now. Re-evaluate on the next bar, or adjust the recipe — or trade it anyway, by hand.'
          : 'This is a decision, not an order yet. Execute it here (the ticket is filled from the plan), or put the strategy on a desk. Risk checks every order.'}
          action={result.decision === 'WAIT' ? 'Trade it anyway' : 'Execute this plan'} onAction={() => setExec(true)} />
        {exec && result.plan && <ExecutePanel title={`Execute · ${result.decision === 'WAIT' ? `${result.plan.side} (against WAIT)` : result.decision} ${result.symbol}`}
          onClose={() => setExec(false)} preset={{ instrument_id: w.instrument, account_id: account, side: result.plan.side,
            order_type: String(result.plan.entry_from).startsWith('level') ? 'LIMIT' : 'MARKET', limit_price: result.plan.entry, stop_loss: result.plan.stop,
            take_profit: result.plan.target1, origin: { kind: 'EI_EVALUATION', evaluation_id: result.evaluation_id },
            reason: `Execution intelligence ${result.decision} · score ${result.score} · ${result.timeframe} ${result.bar_time && !isNaN(new Date(result.bar_time).getTime()) ? new Date(result.bar_time).toISOString().slice(0, 16) : 'no bar'}` }} />}
        <small className="cfg-note">Inputs fingerprint {result.input_fingerprint} · {result.bars} closed bars.</small>
      </div>}
    </section>
  </fieldset>;
}
