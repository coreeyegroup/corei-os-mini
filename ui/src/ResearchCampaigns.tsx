import { useState, type FormEvent } from 'react';
import { openWorkflow } from './StrategyWorkflow';
import { useRecordField, writeRecordContext } from './workspaceLinks';
import { openStrategyVersion, goto } from './nav';
import { api, Field } from './Configuration';
import { money, Msg, num, pill, useData, when, type Ctx } from './StageShell';
import './research-campaigns.css';

const ROOT = 'trading/research-campaigns';
const FRAMES = ['M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'];
const STATUSES = ['CANDIDATE', 'HOLD', 'BLOCKED', 'INCOMPATIBLE', 'COMPONENT', 'ERROR'];
const COST_FIELDS = { spread_bps: 'Spread', fee_bps: 'Fee / side', slippage_bps: 'Slippage / side' } as const;
const asDate = (daysAgo: number) => new Date(Date.now() - daysAgo * 86_400_000).toISOString().slice(0, 10);
const count = (n: number) => n.toLocaleString();

type CostField = keyof typeof COST_FIELDS;
type Cost = Record<CostField, string> & { label: string };
type Key = { instrument: string; timeframe: string; recipe: string };
type Metrics = { net_pnl: string; trades: number; max_drawdown_pct: string; currency: string; return_pct: string };
type Result = Key & {
  status: string; account_code?: string; broker_symbol?: string; input_digest?: string;
  paper_decision?: string; paper_draft: boolean;
  detail: { reason: string; screening?: Record<string, Metrics>; holdout?: Record<string, Metrics>;
    last_profitable_tier?: string | null; forward_windows?: { start: string; end: string; typical: Metrics }[] };
};
type Options = {
  rules?: { key: string; label: string; saved: boolean; version_id?: string; timeframe: string | null }[];
  instruments: { symbol: string; asset_class: string; account_code: string | null }[];
  accounts: { id: string; code: string }[];
  catalogue_count: number; cost_profiles: Record<string, Cost[]>;
};
type Saved = { id: string; name: string; status: string; created_at: string };
type Review = { kind: string; actor: string; created_at: string; detail: {
  decision?: string; reason?: string; candidate?: Key; currency?: string; net_change?: string; strategy_code?: string; version_id?: string;
  return_pct?: string; daily_drawdown_pct?: string; capital_per_instrument?: string;
  high_cost?: { return_pct: string; daily_drawdown_pct: string };
  members?: (Key & { standalone: string; allocation: Record<string, { trades: number; unaffordable_entries: number }> })[];
} };
type Campaign = {
  id: string; status: string; request: { name: string; start: string; holdout: string; end: string; timeframes: string[] };
  cases: number; counts: { status: string; count: number }[]; jobs: { done: number; total: number };
  reviews: Review[]; revision_matches: boolean;
};

function NewCampaign({ options, launch, busy, rule }: { options: Options; launch: (body: unknown) => void; busy: boolean; rule?: NonNullable<Options['rules']>[number] }) {
  const [form, setForm] = useState({ name: 'Catalogue qualification', scope: rule ? 'SAVED' : 'BOTH', capital: '10000',
    min_trades: '20', max_drawdown: '20', preferred_account: '', start: asDate(730), holdout: asDate(180), end: asDate(1) });
  const [timeframes, setFrames] = useState([rule?.timeframe ?? 'H1']);
  const [symbols, setSymbols] = useState<string[]>([]);
  const [all, setAll] = useState(true);
  const [query, setQuery] = useState('');
  const [asset, setAsset] = useState('FX');
  const [overrides, setOverrides] = useState<Record<string, Cost[]>>({});
  const visible = options.instruments.filter(i => i.symbol.includes(query.trim().toUpperCase()));
  const prefix = form.scope === 'SAVED' ? '' : `${options.catalogue_count} catalogue entries · `;
  const set = (key: keyof typeof form, value: string) => setForm({ ...form, [key]: value });
  const updateCost = (index: number, key: CostField, value: string) => {
    const next = (overrides[asset] ?? options.cost_profiles[asset]).map((cost, i) => i === index ? { ...cost, [key]: value } : cost);
    setOverrides({ ...overrides, [asset]: next });
  };
  const [selectedRules, setSelectedRules] = useState<string[]>(rule ? [rule.key] : []);
  const [ruleSearch, setRuleSearch] = useState('');
  const [preview, setPreview] = useState<{ request: string; cases: number; eligible: number; history_ready?: number; history_pending?: number; reasons: Record<string, number> } | null>(null);
  const [checking, setChecking] = useState(false);
  const [previewError, setPreviewError] = useState('');
  const rules = (options.rules ?? []).filter(r => (form.scope === 'BOTH' || r.saved === (form.scope === 'SAVED'))
    && (!r.timeframe || timeframes.includes(r.timeframe)));
  const keys = rules.filter(r => selectedRules.includes(r.key)).map(r => r.key);
  const body = { ...form, timeframes, instruments: all ? [] : symbols, recipe_keys: keys, min_trades: Number(form.min_trades),
    preferred_account: form.preferred_account || null, cost_overrides: overrides };
  const request = JSON.stringify(body);
  const invalid = busy || checking || !timeframes.length || (!all && !symbols.length) || !options.instruments.length || (!!selectedRules.length && !keys.length);
  const preflight = async () => {
    setChecking(true); setPreviewError(''); setPreview(null);
    try { const result = await api(ROOT + '/preflight?check_history=true', 'POST', body); setPreview({ ...result, request }); }
    catch (err) { setPreviewError((err as Error).message); }
    finally { setChecking(false); }
  };
  const submit = (event: FormEvent) => { event.preventDefault(); if (!invalid) launch(body); };
  return <form className="research-form" onSubmit={submit}>
    {rule && <p>Testing <strong>{rule.key}</strong> · {rule.timeframe}</p>}
    <div className="research-grid">
      <Field label="Campaign name"><input required maxLength={100} value={form.name} onChange={e => set('name', e.target.value)} /></Field>
      <Field label="Rules"><select disabled={!!rule} value={form.scope} onChange={e => set('scope', e.target.value)}>
        <option value="BOTH">Catalogue and saved versions</option><option value="CATALOGUE">Catalogue defaults</option><option value="SAVED">Saved versions</option>
      </select></Field>
      <Field label="Collected source"><select value={form.preferred_account} onChange={e => set('preferred_account', e.target.value)}>
        <option value="">Automatic source per instrument</option>{options.accounts.map(a => <option key={a.id} value={a.id}>{a.code}</option>)}
      </select></Field>
    </div>
    <div className="research-grid">
      {([['start','History from'], ['holdout','Holdout starts'], ['end','History to']] as const).map(([key, label]) =>
        <Field key={key} label={label}><input type="date" required value={form[key]} onChange={e => set(key, e.target.value)} /></Field>)}
      <Field label="Capital (instrument quote currency)"><input type="number" required min="0.01" step="0.01" value={form.capital} onChange={e => set('capital', e.target.value)} /></Field>
      <Field label="Minimum trades per period"><input type="number" required min="2" max="10000" value={form.min_trades} onChange={e => set('min_trades', e.target.value)} /></Field>
      <Field label="Max drawdown (%)"><input type="number" required min="0.01" max="100" step="0.01" value={form.max_drawdown} onChange={e => set('max_drawdown', e.target.value)} /></Field>
    </div>
    {!rule && !!options.rules?.length && <details><summary>Choose individual rules · {selectedRules.length ? keys.length + ' selected in scope' : 'All rules in scope'}</summary>
      <input aria-label="Find a campaign rule" placeholder="Rule or strategy code" value={ruleSearch} onChange={e => setRuleSearch(e.target.value)} />
      <button type="button" onClick={() => setSelectedRules([])}>Use all in scope</button>
      <div className="research-symbols">{rules.filter(r => (r.key + ' ' + r.label).toLowerCase().includes(ruleSearch.toLowerCase())).map(r =>
        <label key={r.key}><input type="checkbox" checked={selectedRules.includes(r.key)} onChange={e => setSelectedRules(e.target.checked ? [...selectedRules, r.key] : selectedRules.filter(k => k !== r.key))} />{r.key}</label>)}</div>
    </details>}
    <fieldset className="research-select"><legend>Timeframes</legend>
      {FRAMES.map(tf => <label key={tf}><input type="checkbox" disabled={!!rule} checked={timeframes.includes(tf)}
        onChange={e => setFrames(e.target.checked ? [...timeframes, tf] : timeframes.filter(x => x !== tf))} />{tf}</label>)}
    </fieldset>
    <fieldset className="research-select"><legend>Instrument universe</legend>
      <label><input type="checkbox" checked={all} onChange={e => setAll(e.target.checked)} />All active instruments ({count(options.instruments.length)})</label>
      {!all && <div className="research-universe">
        <div className="research-toolbar"><input aria-label="Find an instrument" placeholder="Find an instrument" value={query} onChange={e => setQuery(e.target.value)} />
          <button type="button" onClick={() => setSymbols([...new Set([...symbols, ...visible.map(i => i.symbol)])])}>Add matching</button>
          <button type="button" onClick={() => setSymbols([])}>Clear selection</button><small>{count(symbols.length)} selected</small></div>
        <div className="research-symbols">{visible.map(i => <label key={i.symbol}><input type="checkbox" checked={symbols.includes(i.symbol)}
          onChange={e => setSymbols(e.target.checked ? [...symbols, i.symbol] : symbols.filter(s => s !== i.symbol))} />
          <span>{i.symbol}<small>{i.account_code ?? 'No collected source'}</small></span></label>)}</div>
      </div>}
    </fieldset>
    <details>
      <summary>Cost scenarios by asset class</summary>
      <p>Scenario inputs are in basis points of price or notional. Quantity uses the instrument minimum.</p>
      <Field label="Asset class"><select value={asset} onChange={e => setAsset(e.target.value)}>{Object.keys(options.cost_profiles).map(a => <option key={a}>{a}</option>)}</select></Field>
      <div className="research-table"><table className="cfg-table compact"><thead><tr><th>Scenario</th>
        {Object.values(COST_FIELDS).map(label => <th key={label}>{label} (bps)</th>)}</tr></thead>
        <tbody>{(overrides[asset] ?? options.cost_profiles[asset]).map((cost, index) => <tr key={cost.label}><th>{cost.label}</th>
          {(Object.entries(COST_FIELDS) as [CostField, string][]).map(([key, label]) => <td key={key}>
            <input aria-label={`${cost.label} ${label}`} type="number" min="0" max="1000" step="any" required value={cost[key]}
              onChange={e => updateCost(index, key, e.target.value)} /></td>)}</tr>)}</tbody></table></div>
    </details>
    {previewError && <p role="alert">{previewError}</p>}
    {preview?.request === request && <section aria-label="Campaign preflight"><strong>{count(preview.eligible)} of {count(preview.cases)} cases eligible</strong>
      {preview.history_ready != null && <p>{count(preview.history_ready)} passed history and minimum-order checks · {count(preview.history_pending ?? 0)} require history checks during the run.</p>}
      <p>Trade counts and qualification are evaluated during the run.</p>
      {Object.entries(preview.reasons).map(([reason, total]) => <p key={reason}>{count(total)} · {reason}</p>)}</section>}
    <div className="research-toolbar"><button type="button" disabled={invalid} onClick={() => void preflight()}>{checking ? 'Checking…' : 'Check scope'}</button>
      <button className="primary" disabled={invalid}>Start campaign</button>
      <small>{prefix}{count(all ? options.instruments.length : symbols.length)} instruments · {count(timeframes.length)} timeframes</small></div>
  </form>;
}

const encode = (r: Key) => JSON.stringify([r.instrument, r.timeframe, r.recipe]);
const statusTone = (s: string) => s === 'CANDIDATE' || s === 'COMPLETED' ? 'ok' : s === 'ERROR' || s === 'FAILED' ? 'live' : s === 'HOLD' ? 'warn' : '';

function CostResult({ result }: { result: Result }) {
  return <details><summary>{result.detail.reason}</summary>
    {result.input_digest && <p className="research-provenance"><strong>{result.account_code} · {result.broker_symbol}</strong>
      <br /><small>History fingerprint <code>{result.input_digest}</code></small></p>}
    {result.detail.screening && <p>Highest profitable screening scenario · {result.detail.last_profitable_tier ?? 'None'}</p>}
    {result.detail.screening && <div className="research-table"><table className="cfg-table compact"><thead><tr>
      <th>Scenario</th><th>Screening net</th><th>Trades</th><th>Drawdown</th><th>Holdout net</th><th>Trades</th><th>Drawdown</th>
    </tr></thead><tbody>{Object.entries(result.detail.screening).map(([tier, screen]) => {
      const test = result.detail.holdout?.[tier];
      return <tr key={tier}><th>{tier}</th><td>{money(screen.net_pnl, screen.currency)}</td><td>{screen.trades}</td>
        <td>{num(screen.max_drawdown_pct)}%</td><td>{test ? money(test.net_pnl, test.currency) : '—'}</td>
        <td>{test?.trades ?? '—'}</td><td>{test ? `${num(test.max_drawdown_pct)}%` : '—'}</td></tr>;
    })}</tbody></table></div>}
    {!!result.detail.forward_windows?.length && <div className="research-table"><table className="cfg-table compact">
      <thead><tr><th>Forward window · typical costs</th><th>Trades</th><th>Net P&amp;L</th></tr></thead>
      <tbody>{result.detail.forward_windows.map(w => <tr key={w.start}>
        <th>{w.start.slice(0, 10)} → {w.end.slice(0, 10)}</th><td>{w.typical.trades}</td><td>{money(w.typical.net_pnl, w.typical.currency)}</td>
      </tr>)}</tbody>
    </table></div>}
  </details>;
}

function CampaignDetail({ id, ctx, refreshList }: { id: string; ctx: Ctx; refreshList: () => void }) {
  const base = `${ROOT}/${id}`;
  const [run, error, refresh] = useData<Campaign>(base, 4000);
  const [status, setStatus] = useState('');
  const [search, setSearch] = useState('');
  const [offset, setOffset] = useState(0);
  const [chosen, setChosen] = useState<Key[]>([]);
  const [portfolioFrame, setPortfolioFrame] = useState('');
  const [review, setReview] = useState<Key | null>(null);
  const [decision, setDecision] = useState('PAPER_CANDIDATE');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const filters = new URLSearchParams({ offset: String(offset), instrument: search.trim(), ...(status ? { status } : {}) });
  const [results, resultError, refreshResults] = useData<{ items: Result[]; more: boolean }>(`${base}/results?${filters}`, 5000);
  const act = async (target: string, body: unknown, after?: (data: { items?: Key[] }) => void) => {
    setMessage(''); setBusy(true);
    try { const result = await api(`${base}/${target}`, 'POST', body); after?.(result); refresh(); refreshResults(); refreshList(); }
    catch (e) { setMessage((e as Error).message); }
    finally { setBusy(false); }
  };
  if (!run) return <div role="status"><Msg error={error} />{!error && 'Loading campaign…'}</div>;
  const complete = run.status === 'COMPLETED', canManage = ctx.canOps || ctx.canRisk;
  const active = run.status === 'QUEUED' || run.status === 'RUNNING';
  const tally = new Map(run.counts.map(x => [x.status, x.count]));
  const done = run.counts.reduce((sum, row) => sum + row.count, 0);
  return <>
    <header className="research-overview">
      <div><h3>{run.request.name}</h3><small>{run.request.start} to {run.request.end} · Holdout from {run.request.holdout} (UTC)</small></div>
      {pill(run.status, statusTone(run.status))}
      {canManage && active && <button disabled={busy} onClick={() => void act('control/pause', {})}>Pause</button>}
      {canManage && run.status === 'PAUSED' && run.revision_matches && <button disabled={busy} onClick={() => void act('control/resume', {})}>Resume</button>}
      {canManage && complete && !!tally.get('ERROR') && run.revision_matches &&
        <button disabled={busy} onClick={() => void act('control/retry', {})}>Retry failed groups</button>}
    </header>
    <progress aria-label="Campaign cases evaluated" value={done} max={run.cases} />
    <small>{count(done)} / {count(run.cases)} cases · {count(run.jobs.done)} / {count(run.jobs.total)} instrument and timeframe groups</small>
    {!run.revision_matches && <p role="status">The evaluator changed since this campaign started. Saved results remain available.</p>}
    <Msg error={message || error || resultError} />
    <div className="research-statuses" aria-label="Filter campaign results">
      <button aria-pressed={!status} onClick={() => { setStatus(''); setOffset(0); }}>All {count(done)}</button>
      {STATUSES.map(s => <button key={s} aria-pressed={status === s} onClick={() => { setStatus(s); setOffset(0); }}>
        {s.toLowerCase()} {count(tally.get(s) ?? 0)}</button>)}
    </div>
    <div className="research-toolbar">
      <input aria-label="Filter results by instrument" placeholder="Filter by instrument" maxLength={32} value={search} onChange={e => { setSearch(e.target.value); setOffset(0); }} />
      {canManage && complete && <>
        <select aria-label="Portfolio timeframe" value={portfolioFrame || run.request.timeframes?.[0] || 'H1'} onChange={e => setPortfolioFrame(e.target.value)}>
          {(run.request.timeframes ?? ['H1']).map(tf => <option key={tf}>{tf}</option>)}
        </select>
        <button disabled={busy || (tally.get('CANDIDATE') ?? 0) < 2}
          onClick={() => void act('shortlist', { timeframe: portfolioFrame || run.request.timeframes?.[0] || 'H1' }, data => {
            setChosen(data.items ?? []);
            if (!data.items?.length) setMessage('At least two qualified instruments in one currency are needed for this timeframe.');
          })}>Suggest portfolio</button>
        <button disabled={busy || chosen.length < 2}
          onClick={() => void act('portfolio', { candidates: chosen }, () => setChosen([]))}>Compare portfolio ({chosen.length})</button>
      </>}
      {!!chosen.length && <button onClick={() => setChosen([])}>Clear selection</button>}
    </div>
    {!!chosen.length && <div className="research-toolbar">
      {chosen.map(key => <button key={encode(key)} aria-label={`Remove ${key.instrument} ${key.recipe} from portfolio`}
        onClick={() => setChosen(chosen.filter(c => encode(c) !== encode(key)))}>{key.instrument} · {key.recipe} ×</button>)}
    </div>}
    <div className="research-table"><table className="cfg-table compact"><thead><tr>
      <th>Instrument</th><th>Timeframe</th><th>Rules</th><th>Status</th><th>Holdout · typical</th><th>Drawdown</th><th>Evidence</th>
    </tr></thead><tbody>{results?.items.map(r => {
      const key = { instrument: r.instrument, timeframe: r.timeframe, recipe: r.recipe };
      const selected = chosen.some(c => encode(c) === encode(key)), test = r.detail.holdout?.Typical;
      return <tr key={encode(key)}><th>{r.instrument}</th><td>{r.timeframe}</td><td>{r.recipe}</td><td>{pill(r.status, statusTone(r.status))}</td>
        <td>{test ? money(test.net_pnl, test.currency) : '—'}</td><td>{test ? `${num(test.max_drawdown_pct)}%` : '—'}</td>
        <td><CostResult result={r} />{complete && r.status === 'CANDIDATE' && <>
          {ctx.canRisk && <button onClick={() => { setReview(key); setReason(''); setDecision('PAPER_CANDIDATE'); }}>Review</button>}
          {canManage && r.paper_decision === 'PAPER_CANDIDATE' && !r.paper_draft &&
            <button disabled={busy || !run.revision_matches} onClick={() => void act('paper-draft', key)}>Create Paper draft</button>}
          {canManage && <label className="research-pick"><input type="checkbox" checked={selected} disabled={!selected && chosen.length >= 12}
            aria-label={`Add ${r.instrument} ${r.recipe} to portfolio comparison`}
            onChange={e => setChosen(e.target.checked ? [...chosen, key] : chosen.filter(c => encode(c) !== encode(key)))} />Portfolio</label>}</>}</td></tr>;
    })}
      {!results?.items.length && <tr><td colSpan={7}>{results ? 'No results match the current filter.' : 'Loading results…'}</td></tr>}
    </tbody></table></div>
    {(offset > 0 || results?.more) && <div className="research-toolbar">
      <button disabled={offset === 0} onClick={() => setOffset(offset - 50)}>Previous</button><small>Page {offset / 50 + 1}</small>
      <button disabled={!results?.more} onClick={() => setOffset(offset + 50)}>Next</button>
    </div>}
    {review && <form className="research-form" onSubmit={e => { e.preventDefault(); void act('review', { candidate: review, decision, reason }, () => setReview(null)); }}>
      <h4>Review {review.instrument} · {review.timeframe} · {review.recipe}</h4>
      <Field label="Research decision"><select value={decision} onChange={e => setDecision(e.target.value)}>
        <option value="PAPER_CANDIDATE">Candidate for Paper</option><option value="HOLD">Hold</option>
      </select></Field>
      <Field label="Review reason"><textarea required minLength={5} maxLength={500} value={reason} onChange={e => setReason(e.target.value)} /></Field>
      <div className="research-toolbar"><button className="primary" disabled={busy}>Save review</button><button type="button" onClick={() => setReview(null)}>Cancel</button></div>
    </form>}
    {!!run.reviews.length && <section className="research-journal" aria-label="Campaign journal">
      <h4>Campaign journal</h4>
      {run.reviews.map((entry, i) => <article key={`${entry.created_at}-${i}`}>
        <small>{when(entry.created_at)} · {entry.actor}</small>
        {entry.kind === 'PORTFOLIO' ? <>
          <strong>Equal capital allocation · Held-out daily equity</strong>
          <span>{money(entry.detail.net_change, entry.detail.currency)} · Return {num(entry.detail.return_pct)}% · Daily drawdown {num(entry.detail.daily_drawdown_pct)}%</span>
          <span>High costs · Return {num(entry.detail.high_cost?.return_pct)}% · Daily drawdown {num(entry.detail.high_cost?.daily_drawdown_pct)}%</span>
          <span>{money(entry.detail.capital_per_instrument, entry.detail.currency)} per instrument</span>
          <span>{entry.detail.members?.map(m => `${m.instrument} ${m.recipe} · ${m.allocation.Typical.trades} trades · ${m.allocation.Typical.unaffordable_entries} budget refusals · standalone ${m.standalone}%`).join(' | ')}</span>
        </> : entry.kind === 'PAPER_DRAFT' ? <>
          <strong>{entry.detail.strategy_code} · {entry.detail.candidate?.instrument} · {entry.detail.candidate?.timeframe}</strong>
          <span>Draft ready for version approval.</span>{entry.detail.strategy_code && entry.detail.version_id
            ? <button onClick={() => openStrategyVersion('review', entry.detail.strategy_code!, entry.detail.version_id!)}>Review this draft</button>
            : <button onClick={() => goto('Strategies', 'registry')}>Open strategy registry</button>}
        </> : <><strong>{entry.detail.candidate?.instrument} · {entry.detail.candidate?.timeframe} · {entry.detail.candidate?.recipe} · {entry.detail.decision?.toLowerCase().replaceAll('_', ' ')}</strong>
          <span>{entry.detail.reason}</span></>}
      </article>)}
    </section>}
  </>;
}

export default function ResearchCampaigns({ ctx }: { ctx: Ctx }) {
  const canManage = ctx.canOps || ctx.canRisk;
  const [options, optionError] = useData<Options>(canManage ? `${ROOT}/options` : null, 0);
  const chosen = useRecordField('Strategies', 'research', 'run');
  const strategy = useRecordField('Strategies', 'research', 'strategy');
  const version = useRecordField('Strategies', 'research', 'strategy_version');
  const rule = options?.rules?.find(item => item.version_id === version);
  const [saved, error, refresh] = useData<{ items: Saved[] }>(version ? ROOT + '?strategy_version_id=' + version : ROOT, 6000);
  const setChosen = (run: string) => { writeRecordContext('Strategies', 'research', { run, strategy, strategy_version: version }); goto('Strategies', 'research'); };
  const [showForm, setShowForm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const setup = showForm || Boolean(version && !chosen);
  const current = chosen || (!version ? saved?.items[0]?.id : '') || '';
  const start = async (body: unknown) => {
    setBusy(true); setMessage('');
    try { const run = await api(ROOT, 'POST', body); setChosen(run.id); setShowForm(false); refresh(); }
    catch (e) { setMessage((e as Error).message); }
    finally { setBusy(false); }
  };
  return <section className="research-panel" aria-label="Research campaigns">
    <div className="research-toolbar">
      {!!saved?.items.length && <select aria-label="Open research campaign" value={current} onChange={e => setChosen(e.target.value)}>
        {current && !saved.items.some(i => i.id === current) && <option value={current}>New campaign</option>}
        {saved.items.map(r => <option key={r.id} value={r.id}>{r.name} · {when(r.created_at)} · {r.status.toLowerCase()}</option>)}
      </select>}
      {canManage && (!version || chosen) && <button className="primary" aria-expanded={showForm} onClick={() => setShowForm(!showForm)}>{showForm ? 'Close setup' : 'New campaign'}</button>}
    </div>
    {strategy && version && <button onClick={() => openWorkflow(strategy, version)}>Return to version workflow</button>}
    <Msg error={message || error || (setup ? optionError : '')} />
    {canManage && setup && (options ? version && !rule ? <p role="status">This version is unavailable for new research.</p>
      : <NewCampaign key={version} options={options} rule={rule} launch={body => void start(body)} busy={busy} />
      : !optionError && <span role="status">Loading universe…</span>)}
    {current ? <CampaignDetail key={current} id={current} ctx={ctx} refreshList={refresh} />
      : saved && !setup && <p>No campaigns yet. A campaign tests the catalogue across your instrument universe and keeps the results for review.</p>}
  </section>;
}
