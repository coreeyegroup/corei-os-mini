/* Strategy workflow links (1.32.0, DEC-181).
 * Why: the per-version "Strategy workflow" screen duplicated the Strategy Studio (one strategy from idea to run). The screen
 * was removed; every "open the workflow" link (registry, library, research campaigns) now opens the Studio on that version,
 * and the old address (Strategies › workflow) redirects there.
 * Must never: lose the version a link points at (no version → the Studio opens the strategy's latest version). */
import { openStudio } from './nav';

export function openWorkflow(strategy: string, version?: string) {
  openStudio(version || '', 'flow-build', strategy);
}
