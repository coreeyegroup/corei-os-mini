/* Layout that follows the person, and role layouts (1.26.0, CR-38 and simplification P-E).
 *
 * Why it exists: the workstation layout (open tabs, side bars, appearance, pinned pages) was kept per browser, so a
 * trader who moved from the office to a laptop started from an empty screen; and a first-time retail user met the same
 * seventeen pages as a risk officer. Both are solved without taking anything away:
 *  - Settings › Layout › "Layout follows": This browser (default, as before) or My account — the layout is then saved
 *    to the account (operator/prefs, key workbench.layout.v1) and restored in any browser.
 *  - Settings › Startup › "Role layout": None (default) or a role. Choosing a role pins that role's pages first in the
 *    rail. Every page stays in the rail, in Ctrl+K and in the menus; a role layout only orders and pins, never hides.
 * Purpose: useLayoutSync (load once, save on change while syncing) and ROLE_LAYOUTS (the pages each role pins).
 * Must never: hide or remove a page; send anything but presentation preferences; overwrite the layout of a detached
 * window; save when the account setting says "This browser".
 * Dependencies: Configuration.api, userSettings. Consumers: App.
 * Architectural position: UI preferences.
 */
import { useEffect, useRef } from 'react';
import { api } from './Configuration';
import { setting } from './userSettings';

export const SYNC_KEY = 'workbench.layout.v1';

/** The pages each role pins first (in this order). Every other page stays where it is. */
export const ROLE_LAYOUTS: Record<string, string[]> = {
  RETAIL: ['Overview', 'Strategy Studio', 'Strategies', 'Portfolio', 'Execution'],
  TRADER: ['My Workspaces', 'Market data', 'Signals', 'Strategies', 'Execution', 'Portfolio'],
  QUANT: ['Strategy Studio', 'Strategies', 'Signals', 'Intelligence', 'Market data'],
  RISK: ['Risk', 'Portfolio', 'Post-trade', 'Execution', 'Strategies'],
  OPS: ['Operations', 'Infrastructure', 'Market data', 'Post-trade', 'Configuration'],
  ADMIN: ['Configuration', 'Infrastructure', 'Operations', 'Overview'],
};

type Snapshot = { layout: unknown; appearance: unknown; pinned: string[] };

export function useLayoutSync(snapshot: Snapshot, apply: (s: Snapshot) => void, detached: boolean) {
  const loaded = useRef(false), timer = useRef<number | undefined>(undefined);
  const sync = setting<string>('workbench.sync') === 'ACCOUNT';
  useEffect(() => {   // restore once per page when the layout follows the account
    if (!sync || detached || loaded.current) return;
    loaded.current = true;
    void api('operator/prefs').then((p: Record<string, any>) => {
      const s = p?.[SYNC_KEY];
      if (s && typeof s === 'object' && s.layout) apply(s as Snapshot);
    }).catch(() => undefined);
  }, [sync, detached]); // eslint-disable-line react-hooks/exhaustive-deps
  const json = JSON.stringify(snapshot);
  useEffect(() => {   // save (debounced) while syncing
    if (!sync || detached || !loaded.current) return;
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => { void api(`operator/prefs/${SYNC_KEY}`, 'PUT', { value: snapshot }).catch(() => undefined); }, 1200);
    return () => window.clearTimeout(timer.current);
  }, [json, sync, detached]); // eslint-disable-line react-hooks/exhaustive-deps
}

/** Pin a role's pages first, keeping every other pinned page after them. */
export function rolePins(role: string, current: string[], all: readonly string[]): string[] {
  const first = (ROLE_LAYOUTS[role] ?? []).filter(v => all.includes(v));
  return [...first, ...current.filter(v => !first.includes(v))];
}
