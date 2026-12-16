/* Proof.tsx — a formula's measured status (research proof) wherever the formula is shown.
 *
 * Why it exists: research (Signal truth) measures each formula per instrument × timeframe, but before 1.41.0 only the
 * cockpit showed the result; Signals and other screens listed the same formulas with no word on whether they were
 * proven (Part A map, 14 Dec 2026, finding #2). Purpose: one chip, one meaning, everywhere.
 * Responsibilities: load the statuses of one instrument × timeframe once (shared by every chip on the screen); render a
 * chip with status, t and edge; open the formula's card (evidence, promote) on click.
 * Must never: compute or change a status (the research run and the card's buttons do that); hide a formula that has no
 * status (it is shown as "not measured").
 * Depends on: Configuration.api, StageShell.useData. Consumers: SignalLibrary (Explain, Rank), Cockpit.
 * Architectural position: shared UI piece of the Signal intelligence home.
 */
import { useData, type Row } from './StageShell';
import './cockpit.css';

export const PROOF_TEXT: Record<string, string> = {
  PRODUCTION: 'production', VALIDATED: 'proven', WATCH: 'on watch', CANDIDATE: 'not proven', NEEDS_DATA: 'needs data', RETIRED: 'retired',
};

/** Statuses of every formula on one instrument (source "account|symbol") and timeframe; null while loading. */
export function useProof(src: string, tf: string): Record<string, Row> | null {
  const [account, ...rest] = (src || '').split('|');
  const symbol = rest.join('|');
  const [d] = useData<Row>(account && symbol && tf ? `cockpit/truth/status?account_id=${account}&symbol=${encodeURIComponent(symbol)}&tf=${tf}` : null, 300_000, [src, tf]);
  return d ? (d.items ?? {}) : null;
}

export function ProofChip({ cell, open }: { cell?: Row | null; open?: () => void }) {
  const st = cell?.status ?? 'NOT_MEASURED';
  const label = PROOF_TEXT[st] ?? 'not measured';
  const detail = cell ? `${label}: t ${cell.t ?? '–'}, edge ${cell.edge_r == null ? '–' : `${cell.edge_r >= 0 ? '+' : ''}${Number(cell.edge_r).toFixed(3)} R`}, `
    + `${cell.n ?? 0} signals, TP1 ${cell.p_tp1 == null ? '–' : `${Math.round(cell.p_tp1 * 1000) / 10} %`} vs ${cell.baseline_p == null ? '–' : `${Math.round(cell.baseline_p * 1000) / 10} %`} random`
    : 'not measured on this instrument and timeframe: run research (Signals › Formula proof)';
  const cls = st === 'PRODUCTION' || st === 'VALIDATED' ? 'ok' : st === 'WATCH' ? 'warn' : 'off';
  return open && cell
    ? <button type="button" className={`proof-chip ${cls}`} title={`${detail}. Click for the evidence.`} onClick={open}>{label}{cell.t != null ? ` · t ${Number(cell.t).toFixed(1)}` : ''}</button>
    : <span className={`proof-chip ${cls}`} title={detail}>{label}{cell?.t != null ? ` · t ${Number(cell.t).toFixed(1)}` : ''}</span>;
}
