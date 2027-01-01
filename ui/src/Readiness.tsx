/* One readiness answer for a strategy (1.49.0, Part 3C): the label, the next step, the reasons, the Paper record and the
 * state of each gate, drawn the same way by the Strategy book, Strategies & evidence, Strategy Studio and the desks.
 * Why: three screens gave three next steps for one strategy; "0 of 7 gates passed" did not tell never evaluated from
 * failed; health stood alone, without its date and without the result after costs.
 * Purpose: useReadiness() (every strategy's answer from /api/strategy-intel/readiness); ReadyPill; GatePills and
 * gateSummary (never evaluated, passed, failed, expired, waived as five states); RecordLine (active days, closed trades,
 * result after costs with its denominators, health and decay with the time they were measured); ReadinessPanel; RunsLine
 * (one sentence about what is running, from the run records); GateTable (the seven gates with state, who, when, for
 * which version, and what failed).
 * Must never: work out a state, a next step or a count itself (the server's answer is shown word for word); hide a
 * reason, a date or "not measured"; approve, move or activate anything. */
import { useData, when, type Row } from './StageShell';

export const GATE_IDS = ['G0', 'G1', 'G2', 'G3', 'G4', 'G5', 'G6'];
const GATE_CLS: Record<string, string> = { PASSED: 'ok', FAILED: 'live', NEVER: 'off', EXPIRED: 'warn', WAIVED: 'warn' };
const GATE_MARK: Record<string, string> = { PASSED: '✓', FAILED: '✗', NEVER: '–', EXPIRED: '⌛', WAIVED: 'w' };
export const GATE_WORD: Record<string, string> = { PASSED: 'passed', FAILED: 'failed', NEVER: 'never evaluated', EXPIRED: 'expired', WAIVED: 'waived' };
const READY_CLS: Record<string, string> = { READY_FOR_PILOT: 'ok', REVIEW_PAPER: 'live', PAPER_INCOMPLETE: 'warn', VERSION_APPROVED: 'demo', LIVE: 'live',
  PILOT: 'warn', RETIRED: 'off', VALIDATED: 'demo', RESEARCH: 'demo', DRAFT: 'off', IDEA: 'off' };

/** Every strategy's answer, keyed by strategy id, plus the one line about what is running. */
export function useReadiness(every = 30_000): [Record<string, Row>, Row | null, () => void] {
  const [d, , reload] = useData<Row>('strategy-intel/readiness', every);
  return [d?.items ?? {}, d?.runs ?? null, reload];
}

export function ReadyPill({ r }: { r?: Row | null }) {
  if (!r) return <span className="cfg-note">–</span>;
  return <span className={`cfg-pill ${READY_CLS[r.state] ?? ''}`} title={(r.reasons ?? []).join('\n') || r.next_step}>{r.label}</span>;
}

/** "2 passed · 1 failed · 4 never evaluated": the five states counted apart. */
export function gateSummary(states?: Record<string, Row> | null): string {
  if (!states) return '';
  const n = (s: string) => GATE_IDS.filter(g => states[g]?.state === s).length;
  return ['PASSED', 'FAILED', 'WAIVED', 'EXPIRED', 'NEVER'].filter(s => n(s)).map(s => `${n(s)} ${GATE_WORD[s]}`).join(' · ');
}

export function GatePills({ states, summary }: { states?: Record<string, Row> | null; summary?: boolean }) {
  if (!states) return <span className="cfg-note">–</span>;
  return <span className="sflow-gates" aria-label={`Gates: ${gateSummary(states)}`}>
    {summary && <small>{gateSummary(states)}</small>}
    {GATE_IDS.map(g => { const s = states[g]; return <span key={g} className={`cfg-pill ${GATE_CLS[s?.state] ?? 'off'}`}
      title={`${g} · ${s?.name ?? ''}: ${s?.text ?? 'Never evaluated'}${s?.failing?.length ? `\n${s.failing.join('\n')}` : ''}`}>{g} {GATE_MARK[s?.state] ?? '–'}</span>; })}</span>;
}

/** The Paper record of the candidate: sample, result after costs with what it is counted over, health and decay with their time. */
export function RecordLine({ r }: { r?: Row | null }) {
  const rec = r?.record;
  if (!rec) return null;
  const p = rec.performance ?? {}, need = rec.needs ?? {};
  return <p className="ready-line" aria-label="Paper record">
    <b>Paper record:</b> {rec.account} · {rec.symbol} {rec.timeframe} · {String(rec.status).toLowerCase()} ({rec.chosen}) ·{' '}
    {rec.active_days?.days ?? 0} of {need.paper_days ?? '–'} active days · {p.closed_trades ?? 0} of {need.paper_trades ?? '–'} closed trades ·{' '}
    <b>result after costs: {p.net_after_costs != null ? `${p.net_after_costs} ${p.currency ?? ''}` : `not measured (${p.not_measured})`}</b>
    {p.net_after_costs != null && <> over {p.closed_trades} closed trades, {p.fills} fills, {p.signals} evaluated signals (costs {p.costs})</>} ·{' '}
    operational health: {rec.health != null ? `${rec.health}, measured ${when(rec.measured_at)}` : 'not measured'} · decay: {rec.decay ? String(rec.decay).toLowerCase().replace('_', ' ') : 'not measured'}
  </p>;
}

/** The whole answer for one strategy: label, next step, reasons, record, candidate, what differs, what else applies. */
export function ReadinessPanel({ r }: { r?: Row | null }) {
  if (!r) return null;
  const c = r.candidate;
  return <div className="readiness" aria-label="Readiness">
    <p className={`next-step ${r.state === 'READY_FOR_PILOT' ? 'done' : 'todo'}`} aria-label="Next step"><ReadyPill r={r} /> <b>Next:</b> <span>{r.next_step}</span></p>
    {!!r.reasons?.length && <ul className="dk-unmet" aria-label="Still needed">{r.reasons.map((x: string) => <li key={x}>{x}</li>)}</ul>}
    <RecordLine r={r} />
    {c && <p className="ready-line" aria-label="Candidate"><b>Candidate:</b> v{c.number} ({String(c.state).toLowerCase()}) · {c.basis_text} · logic #{String(c.logic_hash).slice(0, 10)}
      {c.state === 'APPROVED' && !c.evidence_snapshot && <> · approved {when(c.approved_at)} by {c.approved_by}; no evidence snapshot was stored with this approval</>}</p>}
    {r.records_differ && <p className="ready-line warn" role="status"><b>Records differ:</b> {r.records_differ.text}</p>}
    {r.limited && <p className="ready-line">Limited to the accounts you are granted: runs on other accounts are not counted here.</p>}
    {!!r.also?.length && <p className="cfg-note">{r.also.join(' ')}</p>}
  </div>;
}

/** One sentence about what is running ("0 run(s) active, 20 paused … Nothing is evaluated while every run is paused"). */
export function RunsLine() {
  const [r] = useData<Row>('strategy-intel/runs-line', 30_000);
  if (!r) return null;
  return <p className={`ready-line ${!r.active && r.paused ? 'warn' : ''}`} role="status" aria-label="Runs">{r.text}</p>;
}

/** The seven gates as stored: state, the sentence that says who evaluated it when and for which version, what failed. */
export function GateTable({ states }: { states?: Record<string, Row> | null }) {
  if (!states) return null;
  return <table className="cfg-table compact" aria-label="Gate states"><tbody>{GATE_IDS.map(g => { const s = states[g] ?? {};
    return <tr key={g}><td>{g} <small>{s.name}</small></td><td><span className={`cfg-pill ${GATE_CLS[s.state] ?? 'off'}`}>{GATE_WORD[s.state] ?? 'never evaluated'}</span></td>
      <td><small>{s.text ?? 'Never evaluated'}</small>{(s.failing ?? []).map((f: string) => <div key={f}><span className="down">✗</span> <small>{f}</small></div>)}</td></tr>; })}</tbody></table>;
}
