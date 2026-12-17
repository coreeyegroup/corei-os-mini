/* FormulaProof.tsx — Signals › Formula proof: pick an instrument, run research, see what passed and act on it.
 *
 * Why it exists: the first proof screen (1.39.0, reused in 1.41.0) asked for typed symbols, gave no sign that "Run now"
 * had been pressed, listed every run without saying what it covered and left the result in a raw table; the owner
 * could not tell whether research had finished or what it found (16-17 Dec 2026). Purpose: three steps on one page.
 * Responsibilities: 1) pick the instrument (dropdown), timeframes (with the stored history of each) and formulas;
 * 2) start a run and show its progress until it ends, refusing a second run while one goes; 3) show the result as a
 * banner and as cards grouped by what to do (approve, in use, close to passing, the rest), each opening the formula's
 * card; keep every run and the full cell table one click away.
 * Must never: decide a status (the research run and the card's buttons do); hide a formula (every group can be opened).
 * Depends on: Configuration.api, StageShell (useData, Msg, pill), Cockpit (FormulaCard, ResearchPane), nav.goto.
 * Consumers: Signals › Formula proof (TradingViews), Signal cockpit › Research factory.
 * Architectural position: UI of the Signal intelligence home (DEC-202, DEC-205).
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { api } from './Configuration';
import { Msg, pill, useData, type Ctx, type Row } from './StageShell';
import { FormulaCard, ResearchPane } from './Cockpit';
import { goto } from './nav';
import './cockpit.css';

const TFS = ['M15', 'M30', 'H1', 'H4', 'D1'];
const KEY = 'corei-os-mini.proof.target';
const keyOf = (t: Row) => `${t.account_id}|${t.broker_symbol}`;
const num = (v: unknown) => (v == null || v === '' ? null : Number(v));
const pct = (v: unknown) => { const x = num(v); return x == null ? '–' : `${(x * 100).toFixed(1)} %`; };
const tFmt = (v: unknown) => { const x = num(v); return x == null ? '–' : x.toFixed(1); };
const secs = (r: Row) => r.finished_at ? Math.round((Date.parse(r.finished_at) - Date.parse(r.started_at)) / 1000) : Math.round((Date.now() - Date.parse(r.started_at)) / 1000);
const short = (s: string) => s.replace(/^NSE_INDEX\|/, '').replace(/^NSE_EQ\|/, '');

function Card({ c, open }: { c: Row; open: (c: Row) => void }) {
  const why: string[] = c.why_not ?? [];
  return <button type="button" className="proof-card" onClick={() => open(c)} aria-label={`${c.kind} ${c.timeframe} card`}>
    <span className="proof-card-head"><b>{c.kind}</b> <span className="proof-tf">{c.timeframe}</span> {pill(c.status.toLowerCase(), c.status === 'PRODUCTION' || c.status === 'VALIDATED' ? 'ok' : c.status === 'WATCH' ? 'warn' : 'muted')}</span>
    {c.status === 'NEEDS_DATA' ? <small>needs data the platform does not collect</small> : <span className="proof-nums">
      <span>t <b>{tFmt(c.t_stat)}</b></span><span>TP1 <b>{pct(c.p_tp1)}</b> vs {pct(c.baseline_p)} random</span>
      <span>edge <b>{num(c.edge_r) == null ? '–' : `${Number(c.edge_r) >= 0 ? '+' : ''}${Number(c.edge_r).toFixed(3)} R`}</b></span>
      <span>years + <b>{pct(c.stability)}</b></span><span>{c.n_events ?? 0} signals</span></span>}
    {why.length > 0 && c.status === 'CANDIDATE' && <small className="proof-why">{why.slice(0, 2).join(' · ')}</small>}
  </button>;
}

function Group({ title, note, items, open, start = true }: { title: string; note: string; items: Row[]; open: (c: Row) => void; start?: boolean }) {
  const [shown, setShown] = useState(start);
  return <section className="proof-group" aria-label={title}>
    <h4><button type="button" className="link" aria-expanded={shown} onClick={() => setShown(!shown)}>{shown ? '▾' : '▸'} {title} ({items.length})</button> <small>{note}</small></h4>
    {shown && (items.length ? <div className="proof-cards">{items.map(c => <Card key={c.id} c={c} open={open} />)}</div> : <p className="cfg-note">None.</p>)}
  </section>;
}

export default function FormulaProof({ ctx }: { ctx: Ctx }) {
  const [tg] = useData<Row>('cockpit/targets', 120_000);
  const targets: Row[] = tg?.items ?? [];
  const [target, setTarget] = useState('');
  useEffect(() => {
    if (target || !targets.length) return;
    let last = '';
    try { last = localStorage.getItem(KEY) ?? ''; } catch { /* storage off */ }
    setTarget(targets.some(t => keyOf(t) === last) ? last : keyOf(targets[0]));
  }, [targets.length]);
  const pick = (k: string) => { try { localStorage.setItem(KEY, k); } catch { /* storage off */ } setTarget(k); setTfs([]); };
  const [acc, ...rest] = target.split('|');
  const sym = rest.join('|');
  const [hist] = useData<Row>(acc ? `cockpit/history?account_id=${acc}&symbol=${encodeURIComponent(sym)}` : null, 300_000, [target]);
  const depth: Row = hist?.items ?? {};
  const minBars = hist?.min_bars ?? 1000;
  const [tfs, setTfs] = useState<string[]>([]);
  useEffect(() => { if (hist && !tfs.length) setTfs(TFS.filter(t => (depth[t]?.bars ?? 0) >= minBars)); }, [hist]);
  const [which, setWhich] = useState<'ALL' | 'LIBRARY' | 'PICK'>('ALL');
  const [picked, setPicked] = useState('');
  const [defs] = useData<Row>(which === 'LIBRARY' ? 'trading/signal-library/definitions' : null, 0, [which]);

  const [runs, , reloadRuns] = useData<Row>('cockpit/truth/runs', 0);
  const [cells, , reloadCells] = useData<Row>(sym ? `cockpit/truth/cells?symbol=${encodeURIComponent(sym)}&limit=1000` : null, 0, [target]);
  const [mine, setMine] = useState('');            // the run started here
  const [err, setErr] = useState(''), [msg, setMsg] = useState('');
  const [card, setCard] = useState<Row | null>(null);
  const cardRef = useRef<HTMLDivElement>(null);
  const items: Row[] = runs?.items ?? [];
  const running = items.find(r => r.status === 'RUNNING');
  const latest = (mine && items.find(r => r.id === mine)) || items.find(r => (r.scope?.instruments ?? []).some((i: string) => i === target || i === sym));

  // poll while a run goes; when it ends, reload the cells and say what came out
  useEffect(() => {
    if (!running && !(mine && latest?.status === 'RUNNING')) return;
    const id = window.setInterval(() => reloadRuns(), 2000);
    return () => window.clearInterval(id);
  }, [running?.id, mine]);
  const wasRunning = useRef(false);
  useEffect(() => {
    if (running) { wasRunning.current = true; return; }
    if (wasRunning.current) { wasRunning.current = false; reloadCells(); }
  }, [running?.id]);

  const kinds = which === 'LIBRARY' ? (defs?.items ?? defs ?? []).map((d: Row) => d.kind) : which === 'PICK' ? picked.split(/[\s,]+/).map(x => x.trim().toUpperCase()).filter(Boolean) : [];
  const start = async () => {
    setErr(''); setMsg('');
    if (!target || !tfs.length) { setErr('Pick an instrument and at least one timeframe.'); return; }
    try {
      const r = await api('cockpit/truth/run', 'POST', { instruments: [target], timeframes: tfs, ...(kinds.length ? { kinds } : {}) });
      setMine(r.id);
      setMsg(`Started: ${short(sym)}, ${tfs.join(', ')}, ${kinds.length || 'all'} formulas.`);
      reloadRuns();
    } catch (e) { setErr((e as Error).message); }
  };
  const open = (c: Row) => { setCard(card?.id === c.id ? null : c); window.setTimeout(() => cardRef.current?.scrollIntoView?.({ block: 'start', behavior: 'smooth' }), 0); };

  const mineCells: Row[] = useMemo(() => (cells?.items ?? []).filter((c: Row) => String(c.account_id) === acc), [cells, acc]);
  const g = useMemo(() => {
    const by = (f: (c: Row) => boolean) => mineCells.filter(f).sort((a, b) => (num(b.t_stat) ?? 0) - (num(a.t_stat) ?? 0));
    const close = (c: Row) => c.status === 'CANDIDATE' && (num(c.t_stat) ?? 0) >= 2.5 && (c.why_not ?? []).length <= 2;
    return {
      waiting: by(c => c.status === 'VALIDATED'), used: by(c => c.status === 'PRODUCTION'), watch: by(c => c.status === 'WATCH'),
      close: by(close), rest: by(c => ['CANDIDATE', 'RETIRED'].includes(c.status) && !close(c)), needs: by(c => c.status === 'NEEDS_DATA'),
    };
  }, [mineCells]);
  const st: Row = latest?.stats ?? {};
  const prog: Row = st.progress ?? {};
  const cardQ = card ? `account_id=${card.account_id}&symbol=${encodeURIComponent(card.broker_symbol)}&tf=${card.timeframe}` : '';

  return <div className="proof-page">
    <section className="proof-step" aria-label="1. Pick what to test">
      <h4>1 · Pick what to test</h4>
      <div className="intel-bar">
        <label>Instrument <select aria-label="Proof instrument" value={target} onChange={e => pick(e.target.value)}>
          {!targets.length && <option value="">— no collection plan —</option>}
          {targets.map(t => <option key={keyOf(t)} value={keyOf(t)}>{short(t.broker_symbol)} · {t.account_code}{t.proven ? ` · ${t.proven} proven` : t.measured ? ' · researched' : ' · not researched'}</option>)}
        </select></label>
        <label>Formulas <select aria-label="Proof formulas" value={which} onChange={e => setWhich(e.target.value as 'ALL' | 'LIBRARY' | 'PICK')}>
          <option value="ALL">all signal formulas</option><option value="LIBRARY">only my signal library</option><option value="PICK">pick…</option></select></label>
        {which === 'PICK' && <input aria-label="Proof formula codes" placeholder="e.g. CAMARILLA, CPR" value={picked} onChange={e => setPicked(e.target.value)} />}
      </div>
      <div className="proof-tfs" role="group" aria-label="Proof timeframes">
        {TFS.map(t => {
          const d = depth[t]; const enough = (d?.bars ?? 0) >= minBars;
          return <label key={t} className={enough ? '' : 'thin'} title={enough ? '' : `under ${minBars} bars: too little to prove anything`}>
            <input type="checkbox" checked={tfs.includes(t)} disabled={!enough} onChange={e => setTfs(e.target.checked ? [...tfs, t] : tfs.filter(x => x !== t))} />
            <b>{t}</b> <small>{d ? `${Number(d.bars).toLocaleString()} bars since ${String(d.first).slice(0, 4)}` : 'no history'}</small>
          </label>;
        })}
        {TFS.some(t => (depth[t]?.bars ?? 0) < minBars) && <button type="button" onClick={() => goto('Market data', 'backfill')}>Load history…</button>}
      </div>
    </section>

    <section className="proof-step" aria-label="2. Run">
      <h4>2 · Run</h4>
      <div className="intel-bar">
        {(ctx.canOps || ctx.canRisk) && <button type="button" className="primary" disabled={!!running || !tfs.length || !target} onClick={() => void start()}>
          {running ? 'Research running…' : 'Run research'}</button>}
        <span className="cfg-note">{running ? `Running ${short((running.scope?.instruments ?? []).join(', ') || 'the nightly scope')} · ${secs(running)} s` : 'Each run replays every chosen formula as a trade over the full stored history.'}</span>
      </div>
      <Msg error={err} notice={msg} />
      {latest && <div className={`proof-banner ${latest.status.toLowerCase()}`} role="status" aria-live="polite">
        {latest.status === 'RUNNING' ? <>
          <b>Running</b> · {short((st.targets ?? []).join(', ') || sym)} · {(st.timeframes ?? latest.scope?.timeframes ?? []).join(', ')} · {st.formulas ?? '…'} formulas · {secs(latest)} s
          <div className="proof-bar" aria-label="Research progress"><span style={{ width: `${prog.total ? Math.round(100 * prog.done / prog.total) : 5}%` }} /></div>
          <small>{prog.now ? `now: ${short(prog.now)}` : 'starting…'}{prog.total ? ` · step ${prog.done} of ${prog.total}` : ''}</small>
        </> : latest.status === 'FAILED' ? <><b>Failed</b> after {secs(latest)} s: {latest.error}</> : <>
          <b>Done</b> in {secs(latest)} s · {short((st.targets ?? latest.scope?.instruments ?? []).join(', '))} · {(st.timeframes ?? latest.scope?.timeframes ?? []).join(', ')} —{' '}
          <b>{(st.proven ?? []).length} proven</b>{(st.proven ?? []).length ? ` (${st.proven.slice(0, 4).map((p: Row) => `${p.kind} ${p.tf}, t ${tFmt(p.t)}`).join('; ')})` : ''}
          {' · '}{(st.close ?? []).length} close{' · '}{st.needs_data ?? 0} need data the platform does not collect
        </>}
      </div>}
    </section>

    <section className="proof-step" aria-label="3. Results">
      <h4>3 · Results for {short(sym) || '…'}</h4>
      <div ref={cardRef}>{card && <FormulaCard q={cardQ} kind={card.kind} close={() => setCard(null)} ctx={ctx} done={() => { reloadCells(); }} />}</div>
      {!mineCells.length && <p className="cfg-note">Not researched yet: pick the timeframes above and run research.</p>}
      {mineCells.length > 0 && <>
        <Group title="Proven, waiting for approval" note="passed every test: open one and Promote to Production (risk approver)" items={g.waiting} open={open} />
        <Group title="In use (Production)" note="these vote in the Brain and the watches" items={g.used} open={open} />
        {g.watch.length > 0 && <Group title="On watch" note="proven before, failing lately: they do not vote" items={g.watch} open={open} />}
        <Group title="Close to passing" note="the one or two tests they missed" items={g.close} open={open} />
        <Group title="Not proven" note="measured, no reliable edge" items={g.rest} open={open} start={false} />
        <Group title="Need data the platform does not collect" note="e.g. volume on an index, a second symbol" items={g.needs} open={open} start={false} />
      </>}
    </section>

    <details className="proof-more">
      <summary>Every run and every cell (advanced)</summary>
      <ul className="proof-runs" aria-label="Research history">{items.slice(0, 20).map((r: Row) => <li key={r.id}>
        {new Date(r.started_at).toLocaleString()} · {short((r.stats?.targets ?? r.scope?.instruments ?? []).join(', ') || 'nightly scope')} · {(r.stats?.timeframes ?? r.scope?.timeframes ?? []).join('/')} · {r.status.toLowerCase()}
        {r.status === 'DONE' && ` · ${r.stats?.validated ?? 0} proven · ${secs(r)} s`}
      </li>)}</ul>
      <ResearchPane ctx={ctx} />
    </details>
  </div>;
}
