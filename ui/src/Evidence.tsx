/* What a person saw at the broker before closing an uncertain order by hand (1.48.0, DEC-213, EX-06).
 *
 * Why it exists: an Unknown order or amendment could be closed with a reason alone. The server now asks for the broker
 * observation, or the reason none could be obtained; these are the fields for it, the same on every screen that closes
 * one (Execution › Orders, Studio › Structures).
 * Purpose: EVIDENCE (the choices), EvidenceFields (the inputs), evidenceBody (what is sent), evidenceReady (may Record).
 * Must never: decide anything (the server checks the rule); send an order.
 * Dependencies: Configuration (Field), StageShell (Row). Consumers: TradingViews (OrderWindow), StudioFlow.
 * Architectural position: UI form part.
 */
import { Field } from './Configuration';
import { type Row } from './StageShell';

export const EVIDENCE: [string, string][] = [
  ['BROKER_LOOKUP', 'COREI\'s own look-up at the broker ("Look up at the broker")'],
  ['BROKER_TERMINAL', 'The broker\'s terminal or order book, read by me'],
  ['BROKER_STATEMENT', 'The broker\'s statement or trade history'],
  ['BROKER_CONFIRMATION', 'The broker\'s written confirmation'],
  ['NONE', 'No broker evidence could be obtained'],
];

export const evidenceBody = (r: Row) => ({ evidence: r.evidence || 'BROKER_TERMINAL', observed: r.observed || null, no_evidence_reason: r.no_evidence_reason || null });

export const evidenceReady = (r: Row, needsDeal = false) => (r.evidence || 'BROKER_TERMINAL') === 'NONE'
  ? String(r.no_evidence_reason ?? '').trim().length >= 10
  : String(r.observed ?? '').trim().length >= 5 && (!needsDeal || String(r.broker_deal_id ?? '').trim().length > 0);

export function EvidenceFields({ value, onChange, prefix, deal }: { value: Row; onChange: (v: Row) => void; prefix: string; deal?: boolean }) {
  const kind = value.evidence || 'BROKER_TERMINAL';
  return <>
    <Field label="Where you saw it" hint="A reason alone does not close an uncertain order: say what the broker shows, or why nothing could be seen.">
      <select aria-label={`${prefix} evidence`} value={kind} onChange={e => onChange({ ...value, evidence: e.target.value })}>
        {EVIDENCE.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
    {kind === 'NONE'
      ? <Field label="Why no evidence could be obtained" hint="At least 10 characters, for example: the terminal is unreachable since 10:30; support had no reference.">
        <input aria-label={`${prefix} no evidence reason`} value={value.no_evidence_reason ?? ''} onChange={e => onChange({ ...value, no_evidence_reason: e.target.value })} /></Field>
      : <Field label="What you saw" hint="Where you looked, when, and the order, deal or ticket you found or did not find.">
        <input aria-label={`${prefix} observed`} value={value.observed ?? ''} onChange={e => onChange({ ...value, observed: e.target.value })} /></Field>}
    {deal && kind !== 'NONE' && <Field label="Broker deal or trade number" hint="So a later report of the same fill is not counted twice.">
      <input aria-label={`${prefix} deal`} value={value.broker_deal_id ?? ''} onChange={e => onChange({ ...value, broker_deal_id: e.target.value })} /></Field>}
  </>;
}
