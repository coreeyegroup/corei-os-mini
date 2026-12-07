/* Operate path (UX-04, 1.23.0): one list from an empty installation to a reconciled trade, with the next step marked.
 *
 * Why it exists: going from set-up to a running strategy needed too many screens and too much prior knowledge
 * (owner, 5 Dec 2026). The server computes every step from real data (/api/trading/operate): the mode, the set-up
 * gates, then deploy, run, first order, first fill, reconciled. This page lists them; the top bar's Next chip
 * (NextChip) always shows the first step not done.
 * Purpose: the steps per track (Paper, DEMO, LIVE), each with what is missing, how to fix it and an Open button to
 * the screen where it is done. Advanced screens stay where they are; this only points at them.
 * Must never: change anything itself (it reads and navigates only); hide steps after the next one.
 * 1.24.0: the End-to-end check panel runs one recorded pass of the whole flow on an active deployment (paper, or DEMO
 * with the word typed and the password confirmed; never LIVE) and shows each step as it happens.
 * Dependencies: Configuration.api, nav.goto, StageShell.useData. Consumers: Configuration (section "operate"),
 * TopBar (NextChip).
 */
import { useEffect, useState } from 'react';
import { api } from './Configuration';
import { goto } from './nav';
import type { View } from './layout';
import { Msg, useData, type Row } from './StageShell';

const TRACKS: [string, string][] = [['PAPER', 'Paper'], ['DEMO', 'DEMO'], ['LIVE', 'LIVE']];

export function OperatePath() {
  const [track, setTrack] = useState('');
  return <Steps key={track} track={track} setTrack={setTrack} />;   // one load per track, even in a background pane
}

function Steps({ track, setTrack }: { track: string; setTrack: (t: string) => void }) {
  const [p, error, reload] = useData<Row>(`trading/operate${track ? `?track=${track}` : ''}`, 30_000);
  if (!p) return <div className="cfg-pane"><Msg error={error} />{!error && <p role="status">Checking each step…</p>}</div>;
  return <section className="cfg-pane operate">
    <div className="intel-bar">
      <span role="group" aria-label="Track">{TRACKS.map(([t, label]) =>
        <button key={t} aria-pressed={p.track === t} onClick={() => setTrack(t)}>{label}</button>)}</span>
      <b>{p.done} of {p.total} done</b>{p.overridden > 0 && <span className="cfg-pill warn">{p.overridden} by override</span>}
      <button onClick={reload}>Check again</button>
    </div>
    <p className="cfg-note">From an empty installation to a reconciled trade on {p.track === 'PAPER' ? 'paper' : `a ${p.track} account`}. Every step is checked from your real data each time; nothing is ticked by hand.
      {p.complete ? ' Every step is done.' : ' The next step is marked.'}</p>
    <ReadinessStrip track={p.track} />
    <ol className="operate-steps">
      {(p.steps as Row[]).map((s, i) => {
        const next = p.next?.key === s.key;
        const overridden = s.state === 'OVERRIDDEN';   // 1.25.0 (G-05): done by override, not by meeting the gate
        return <li key={s.key} className={overridden ? 'done overridden' : s.done ? 'done' : next ? 'next' : 'open'} aria-current={next ? 'step' : undefined}>
          <span className="operate-mark" aria-hidden="true">{overridden ? '!' : s.done ? '✓' : next ? '→' : i + 1}</span>
          <div><b>{s.title}</b>{next && <span className="cfg-pill warn"> next</span>}{overridden && <span className="cfg-pill warn"> overridden</span>}
            <br /><small>{s.detail}</small>
            {!s.done && s.fix && <><br /><small className="cfg-note">{s.fix}</small></>}</div>
          <button onClick={() => goto(s.goto.view as View, s.goto.section)}>Open →</button>
        </li>;
      })}
    </ol>
    <E2ECheck />
  </section>;
}

const SOURCE_NAMES: Record<string, string> = { SETUP_GATES: 'Setup gates', OPERATE_PATH: 'Operate path', LIVE_POLICY: 'Pre-LIVE policy', DEPLOYMENTS: 'Deployments' };
/** P-A (1.26.0): one readiness answer from every source (gates, path, pre-LIVE policy, deployments); each opens its own screen. */
function ReadinessStrip({ track }: { track: string }) {
  const [r] = useData<Row>(`trading/readiness?track=${track}`, 30_000);
  if (!r) return <p className="cfg-note" aria-busy>Reading readiness…</p>;
  const open = (r.items as Row[]).filter(i => i.state === 'OPEN' || i.state === 'BLOCKED');
  return <details className="cfg-more" aria-label="Readiness from every source">
    <summary>{r.ready ? `Ready for ${track}` : `${r.blocking} item${r.blocking === 1 ? '' : 's'} before ${track}`} — {Object.entries(r.counts as Record<string, Row>).map(([src, c]) =>
      `${SOURCE_NAMES[src] ?? src} ${c.DONE + c.OVERRIDDEN + c.WAIVED}/${c.DONE + c.OVERRIDDEN + c.WAIVED + c.OPEN + c.BLOCKED}`).join(' · ')}
      {r.overridden > 0 && ` · ${r.overridden} overridden`}{r.waived > 0 && ` · ${r.waived} waived`}</summary>
    <ul>{open.map(i => <li key={`${i.source}-${i.code}`}><b>{SOURCE_NAMES[i.source] ?? i.source}</b> · {i.title}{i.detail && ` — ${i.detail}`}
      {i.goto && <button className="linkish" onClick={() => goto(i.goto.view, i.goto.section)}>Open ↗</button>}</li>)}</ul>
  </details>;
}

const STEP_NAMES: Record<string, string> = { START: 'Start', PRICE: 'Fresh price, market open', OPEN_SIGNAL: 'BUY signal → risk → order', OPEN_FILL: 'Order filled',
  POSITION: 'Position opened', CLOSE_SIGNAL: 'FLAT signal → risk → order', CLOSE_FILL: 'Close filled', FLAT: 'Flat again', LINEAGE: 'Trail: signal → order → fill → version', RECONCILED: 'Reconciled', KILL_SWITCH: 'Kill switch on', REFUSED: 'Signal refused, nothing sent', RELEASED: 'Kill switch released', ERROR: 'Error',
  DRILL: 'Drill on Paper only', ORDER: 'Resting drill order', PARTIAL: 'Half filled', REST_CANCELLED: 'Rest cancelled, position kept', LOST_ANSWER: 'Outcome lost (UNKNOWN)',
  NOT_RESENT: 'Never re-sent, duplicate refused', BLIND_CANCEL_REFUSED: 'Blind cancel refused', RESOLVED: 'Resolved by a person, audited', READ_BACK: 'Read back after restart',
  REPLAY_REFUSED: 'Replayed intent refused', TIDIED: 'Drill order cancelled' };   // drills: 1.27.0 (CR-19)

type Scenario = 'FLOW' | 'RISK_REFUSAL' | 'PARTIAL_FILL' | 'UNKNOWN_OUTCOME' | 'RESTART';

/** 1.24.0: one recorded run of the whole flow on a deployment, through the strategy path (signal → risk → order). */
function E2ECheck() {
  const [deps] = useData<Row>('config/deployments?status=ACTIVE', 60_000);
  const [runs, , reloadRuns] = useData<Row>('trading/e2e-checks', 0);
  const [pick, setPick] = useState(''), [word, setWord] = useState(''), [run, setRun] = useState<Row | null>(null);
  const [scenario, setScenario] = useState<Scenario>('FLOW');   // CR-19 (1.26.0, 1.27.0)
  const [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const active = ((deps?.items ?? []) as Row[]).filter(d => d.mode === 'PAPER' || d.environment !== 'LIVE');
  const chosen = active.find(d => d.id === pick);
  const track = chosen ? (chosen.mode === 'PAPER' ? 'PAPER' : chosen.environment) : '';
  useEffect(() => {
    if (!run || run.outcome !== 'RUNNING') return;
    const t = window.setInterval(() => void api(`trading/e2e-checks/${run.id}`).then(r => { setRun(r); if (r.outcome !== 'RUNNING') reloadRuns(); }).catch(() => undefined), 1500);
    return () => window.clearInterval(t);
  }, [run?.id, run?.outcome]);
  const start = async () => {
    setBusy(true); setError('');
    try { const r = await api('trading/e2e-checks', 'POST', { deployment_id: pick, confirm: word, scenario }); setRun(r); if (r.outcome !== 'RUNNING') reloadRuns(); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  return <details className="cfg-more e2e" open>
    <summary>End-to-end check</summary>
    <p className="cfg-note">One recorded run through the same path a strategy uses: a fresh price, a BUY signal through decision, risk and order sending, the fill, the position, a FLAT signal, flat again, reconciled. A pass is kept as evidence. It refuses a deployment that already holds a position and never runs on LIVE.</p>
    <div className="cfg-pair">
      <label>Deployment <select aria-label="Deployment to check" value={pick} onChange={e => { setPick(e.target.value); setWord(''); }}>
        <option value="">Choose an active deployment…</option>
        {active.map(d => <option key={d.id} value={d.id}>{d.strategy_code} v{d.version_number} · {d.instrument_symbol} · {d.account_code} · {d.mode === 'PAPER' ? 'Paper' : d.environment}</option>)}
      </select></label>
      <label>Scenario <select aria-label="Scenario" value={scenario} onChange={e => setScenario(e.target.value as Scenario)}>
        <option value="FLOW">Full flow: open, close, lineage, reconciled</option>
        <option value="RISK_REFUSAL">Risk refusal: kill switch on, signal refused, zero orders</option>
        <option value="PARTIAL_FILL">Drill (Paper): partial fill, rest cancelled, closed</option>
        <option value="UNKNOWN_OUTCOME">Drill (Paper): lost outcome, never re-sent, resolved</option>
        <option value="RESTART">Drill (Paper): restart, state read back, no second order</option>
      </select></label>
      {track && track !== 'PAPER' && <label>Type {track} <input aria-label="Type the environment" value={word} onChange={e => setWord(e.target.value)} placeholder={track} /></label>}
      <button className="primary" disabled={busy || !pick || (track !== 'PAPER' && word.trim().toUpperCase() !== track)} onClick={() => void start()}>Run the check</button>
    </div>
    {track && track !== 'PAPER' && scenario === 'FLOW' && <p className="cfg-note">This sends a real minimum-size order and its close to the {track} broker account, during market hours.</p>}
    {scenario === 'RISK_REFUSAL' && <p className="cfg-note">Engages a kill switch on this deployment (audited; your normal kill-switch alert is sent), checks that the strategy's signal is refused with a reason and that no order leaves COREI, then releases the switch. Partial fills, a lost outcome and a restart have their own Paper drills below.</p>}
    {['PARTIAL_FILL', 'UNKNOWN_OUTCOME', 'RESTART'].includes(scenario) && <p className="cfg-note">A drill injects a fault through the order engine on a Paper deployment (a resting limit order 1% from the market) and leaves it flat with nothing working. On DEMO and LIVE it is refused before anything is sent.</p>}
    {error && <p role="alert" className="cfg-error">{error}</p>}
    {run && <div className="e2e-run" aria-label="Check result">
      <b>{run.outcome === 'RUNNING' ? 'Running…' : run.outcome === 'PASSED' ? 'Passed' : 'Failed'}</b> · {run.strategy_code} {run.symbol} · {run.account_code} · {run.track}
      <ol>{((run.steps ?? []) as Row[]).map((s, i) => <li key={i} className={s.ok ? 'done' : 'open'}>{s.ok ? '✓' : '✗'} {STEP_NAMES[s.key] ?? s.key} <small>({s.ms} ms) {s.detail}</small></li>)}</ol>
    </div>}
    {((runs?.items ?? []) as Row[]).length > 0 && <table className="cfg-table"><thead><tr><th>Started</th><th>Deployment</th><th>Track</th><th>Result</th><th>Stopped at</th></tr></thead>
      <tbody>{((runs!.items) as Row[]).slice(0, 10).map(r => { const failed = ((r.steps ?? []) as Row[]).find(s => !s.ok);
        return <tr key={r.id} onClick={() => setRun(r)}><td>{String(r.started_at).slice(0, 16).replace('T', ' ')}</td><td>{r.strategy_code} {r.symbol} · {r.account_code}</td>
          <td>{r.track}{r.scenario && r.scenario !== 'FLOW' ? ` · ${String(r.scenario).toLowerCase().replace('_', ' ')}` : ''}</td><td>{r.outcome.toLowerCase()}</td><td>{failed ? `${STEP_NAMES[failed.key] ?? failed.key}: ${failed.detail}` : '—'}</td></tr>; })}</tbody></table>}
  </details>;
}

/** The top bar's always-visible pointer to the next step of the firm's target track. */
export function NextChip({ open }: { open: (view: View, section?: string) => void }) {
  const [p] = useData<Row>('trading/operate', 60_000);
  if (!p?.next) return null;
  return <button className="chip warn next-chip" title={`${p.next.title}: ${p.next.detail}${p.next.fix ? ` — ${p.next.fix}` : ''} (${p.track}, ${p.done}/${p.total} done). Click to open.`}
    aria-label={`Next step: ${p.next.title}`} onClick={() => open(p.next.goto.view as View, p.next.goto.section)}>Next: {p.next.title}</button>;
}
