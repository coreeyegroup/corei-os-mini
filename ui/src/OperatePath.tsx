/* Operate path (UX-04, 1.23.0): one list from an empty installation to a reconciled trade, with the next step marked.
 *
 * Why it exists: going from set-up to a running strategy needed too many screens and too much prior knowledge
 * (owner, 5 Dec 2026). The server computes every step from real data (/api/trading/operate): the mode, the set-up
 * gates, then deploy, run, first order, first fill, reconciled. This page lists them; the top bar's Next chip
 * (NextChip) always shows the first step not done.
 * Purpose: the steps per track (Paper, DEMO, LIVE), each with what is missing, how to fix it and an Open button to
 * the screen where it is done. Advanced screens stay where they are; this only points at them.
 * Must never: change anything itself (it reads and navigates only); hide steps after the next one.
 * Dependencies: Configuration.api, nav.goto, StageShell.useData. Consumers: Configuration (section "operate"),
 * TopBar (NextChip).
 */
import { useState } from 'react';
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
      <b>{p.done} of {p.total} done</b>
      <button onClick={reload}>Check again</button>
    </div>
    <p className="cfg-note">From an empty installation to a reconciled trade on {p.track === 'PAPER' ? 'paper' : `a ${p.track} account`}. Every step is checked from your real data each time; nothing is ticked by hand.
      {p.complete ? ' Every step is done.' : ' The next step is marked.'}</p>
    <ol className="operate-steps">
      {(p.steps as Row[]).map((s, i) => {
        const next = p.next?.key === s.key;
        return <li key={s.key} className={s.done ? 'done' : next ? 'next' : 'open'} aria-current={next ? 'step' : undefined}>
          <span className="operate-mark" aria-hidden="true">{s.done ? '✓' : next ? '→' : i + 1}</span>
          <div><b>{s.title}</b>{next && <span className="cfg-pill warn"> next</span>}
            <br /><small>{s.detail}</small>
            {!s.done && s.fix && <><br /><small className="cfg-note">{s.fix}</small></>}</div>
          <button onClick={() => goto(s.goto.view as View, s.goto.section)}>Open →</button>
        </li>;
      })}
    </ol>
  </section>;
}

/** The top bar's always-visible pointer to the next step of the firm's target track. */
export function NextChip({ open }: { open: (view: View, section?: string) => void }) {
  const [p] = useData<Row>('trading/operate', 60_000);
  if (!p?.next) return null;
  return <button className="chip warn next-chip" title={`${p.next.title}: ${p.next.detail}${p.next.fix ? ` — ${p.next.fix}` : ''} (${p.track}, ${p.done}/${p.total} done). Click to open.`}
    aria-label={`Next step: ${p.next.title}`} onClick={() => open(p.next.goto.view as View, p.next.goto.section)}>Next: {p.next.title}</button>;
}
