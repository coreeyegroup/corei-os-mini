/* One glossary for COREI's words (1.26.0, simplification P-D and CR-42).
 *
 * Why it exists: some words meant two things on different pages ("signals", "algorithms", "workspace", "evidence",
 * "active", "reconciled"), which confused new users and the AI agents that read this code. Each meaning now has one
 * name, shown on the pages, in Ctrl+K and here, with where to find it and what not to confuse it with.
 * Purpose: GLOSSARY (term, meaning, where, not to be confused with) and a search helper for Settings › Glossary.
 * Must never: rename a stored value or an API field (only how things are labelled); drop an older word from search —
 * old names stay as synonyms so a person who learnt them still finds the page.
 * Dependencies: none. Consumers: SettingsView (Glossary), nav (Ctrl+K synonyms).
 * Architectural position: UI vocabulary.
 */
export type Term = { term: string; meaning: string; where: string; notThis?: string; formerly?: string };

export const GLOSSARY: Term[] = [
  { term: 'Library score', meaning: 'A Stage 3 signal formula\'s reading on an instrument (−100…+100), before any strategy uses it.', where: 'Signals › Live signal board, Signal library', notThis: 'Strategy signal', formerly: 'signal (on the Signals page)' },
  { term: 'Strategy signal', meaning: 'What a running strategy (or a person) asks for on a closed bar: LONG, SHORT or FLAT, with its reasons.', where: 'Strategies › Strategy signals', notThis: 'Library score' },
  { term: 'Trade decision', meaning: 'What a strategy signal decided: the target position and the order needed to reach it.', where: 'Strategies › Trade decisions; Execution › Decision queue' },
  { term: 'Strategy rules', meaning: 'The rule sets a strategy version can use (EMA crossover, signal blend, calculation graph …).', where: 'Strategies › Strategy rules', notThis: 'Execution algorithms', formerly: 'Algorithms (Strategies)' },
  { term: 'Execution algorithms', meaning: 'Ways to work one order over time as child orders: TWAP, VWAP, POV, iceberg.', where: 'Execution › Execution algorithms', notThis: 'Strategy rules', formerly: 'Algorithms (Execution)' },
  { term: 'Strategy version', meaning: 'One frozen set of rules and parameters. A draft can change; an approved version cannot.', where: 'Strategies › Strategies & evidence', notThis: 'Studio draft' },
  { term: 'Studio draft', meaning: 'Work in progress in Strategy Studio. Saving a revision creates or updates a strategy version.', where: 'Strategy Studio', notThis: 'Strategy version' },
  { term: 'Deployment', meaning: 'One strategy version running on one instrument and account, on Paper or a broker account.', where: 'Strategies › Deployments', notThis: 'Desk' },
  { term: 'Desk', meaning: 'A saved workspace that operates several deployments together (inputs, timeframes, strategies, output).', where: 'My Workspaces', notThis: 'Watch group; Layout', formerly: 'workspace (My Workspaces)' },
  { term: 'Watch group', meaning: 'A group of instruments with intelligence rules and alerts.', where: 'Intelligence › Workspaces', notThis: 'Desk', formerly: 'intelligence workspace' },
  { term: 'Layout', meaning: 'How the screen is arranged: open tabs, side bars, pinned pages. Can follow your account (Settings › Layout).', where: 'Settings › Layout', notThis: 'Desk' },
  { term: 'Readiness evidence', meaning: 'Proof behind a readiness claim per gap ID: test runs, drills, DEMO runs, reviews. Insert-only.', where: 'Configuration › Readiness evidence', notThis: 'Strategy evidence; End-to-end evidence', formerly: 'Evidence (Configuration)' },
  { term: 'Strategy evidence', meaning: 'The backtest (and paper record) an approval rests on, with its scope: instrument, timeframe, runs tried, deflated Sharpe.', where: 'Strategies › Strategies & evidence › Evidence', notThis: 'Readiness evidence' },
  { term: 'Evidence run', meaning: 'The backtest a deployment is based on (chosen, matched or linked at upgrade); drift compares live results with it.', where: 'Strategies › Deployments › Evidence run' },
  { term: 'End-to-end evidence', meaning: 'A passed end-to-end check (full flow or risk refusal), recorded as readiness evidence.', where: 'Configuration › Operate path', notThis: 'Strategy evidence' },
  { term: 'Approved', meaning: 'A strategy version passed its evidence checks (or an exception) and can no longer change.', where: 'Strategies & evidence', notThis: 'Active' },
  { term: 'Active', meaning: 'A deployment is running (it is evaluated on each closed bar). A strategy record can also be active (not retired).', where: 'Deployments; Strategies & evidence', notThis: 'Approved' },
  { term: 'Overridden', meaning: 'A setup gate let through by a time-boxed, audited override — not met.', where: 'Configuration › Operate path, Gates & overrides' },
  { term: 'Reconciled', meaning: 'Broker: COREI\'s book compared with the broker\'s (positions, deals, orders, cash, fees). Paper: each position equals the sum of its fills.', where: 'Post-trade › Reconciliation runs; Operate path' },
  { term: 'Kill switch', meaning: 'An audited stop on new risk for the firm, an account, strategy, instrument or deployment; reducing orders may still go.', where: 'Risk › Kill switches', notThis: 'Runtime switch' },
  { term: 'Runtime switch', meaning: 'Pauses the evaluation of every deployment (no new signals); working orders stay.', where: 'Strategies › Runtime switch', notThis: 'Kill switch' },
  { term: 'Capital event', meaning: 'A dated change of an account\'s capital: initial, reset, deposit or withdrawal. Deposits and withdrawals never count as profit, loss or drawdown.', where: 'Portfolio › Paper accounts' },
  { term: 'Backup feed', meaning: 'A second price source for a deployment, read only while the primary is stale.', where: 'Strategies › Deployments' },
  { term: 'Timeframe override', meaning: 'A deployment runs its approved version on another timeframe; same rules and parameters, evidence must be on that timeframe (required by institutional profiles).', where: 'Strategies › Deployments › Timeframe', notThis: 'Copy to timeframe' },
  { term: 'Copy to timeframe', meaning: 'A new strategy holding a draft copy of the version on another timeframe, so its parameters can differ; it earns its own evidence and approval.', where: 'Strategies › Strategies & evidence', notThis: 'Timeframe override' },
  { term: 'Drill', meaning: 'An end-to-end scenario on Paper that injects a fault (partial fill, lost outcome, restart) through the order engine and proves the safe behaviour.', where: 'Configuration › Operate path', notThis: 'End-to-end evidence' },
  { term: 'Track', meaning: 'Where the guidance leads: Paper, DEMO or LIVE.', where: 'Configuration › Operate path' },
  { term: 'Calculation graph', meaning: 'A calculation drawn as connected steps; an approved graph can score a signal, size, protect or (advisory) check risk.', where: 'Calculation graphs in each stage', notThis: 'Strategy rules' },
];

export function searchGlossary(q: string): Term[] {
  const s = q.trim().toLowerCase();
  return s ? GLOSSARY.filter(t => [t.term, t.meaning, t.where, t.notThis ?? '', t.formerly ?? ''].some(x => x.toLowerCase().includes(s))) : GLOSSARY;
}
