/* Screens by who is looking (1.40.0, DEC-192).
 *
 * Why it exists: the audit of an individual's login (11 Dec 2026) found a personal customer seeing the installation's
 * own controls — Platform mode, the database editor, the archive, the installation banner — next to their trading.
 * Purpose: one map from a screen (a view, or "View:section") to the audience it is for, and useAudience(), which says
 * whether the person looking sees it.
 * Audiences: platform — the developer / platform team only (the server refuses the actions anyway; DEC-192 gate);
 * firm — firms, and anyone who turned on "Show advanced screens"; advanced — everyone who turned it on (on by default
 * for firms and the platform, off for individuals and families); anything not listed is for everyone.
 * Must never: delete or disable a screen (Access › Settings › "Show advanced screens" brings the advanced ones back);
 * hide anything from the platform team; be the security boundary (the server is).
 * Dependencies: accessKit.useMeOrError. Consumers: App (rail), Configuration, Sidebar, MarketData, Access.
 * Architectural position: UI shell helper.
 */
import { useMeOrError, type Row } from './accessKit';

export type Audience = 'platform' | 'firm' | 'advanced';

export const SCREEN_AUDIENCE: Record<string, Audience> = {
  Infrastructure: 'platform',
  'Configuration:mode': 'platform', 'Configuration:database': 'platform', 'Configuration:users': 'platform', 'Configuration:gates': 'platform',
  'Configuration:capabilities': 'advanced', 'Configuration:reference': 'advanced', 'Configuration:instruments': 'advanced',
  'Configuration:mappings': 'advanced', 'Configuration:fx': 'advanced',
  'Market data:archive': 'platform', 'Market data:plans': 'advanced', 'Market data:backfill': 'advanced', 'Market data:gaps': 'advanced',
  'Access:roles': 'firm', 'Access:groups': 'firm', 'Access:import': 'firm',
};

export const AUDIENCE_LABEL: Record<Audience | 'all', string> = { platform: 'Platform team', firm: 'Firms', advanced: 'Advanced', all: 'Everyone' };

export function audienceOf(me: Row | null, failed: boolean) {
  // Unknown (still loading): hide platform screens. Not answered at all (an older server): show everything, as before.
  const known = !!me && 'platform' in me!;   // an answer without "platform" comes from an older server: show everything
  const platform = known ? !!me!.platform : (failed || !!me);
  const kind: string = me?.tenant?.kind ?? 'FIRM';
  const setting = me?.settings?.advanced_screens;
  const advanced = platform || (known ? (setting === undefined ? kind === 'FIRM' : !!setting) : (failed || !!me));
  const sees = (key: string) => {
    const a = SCREEN_AUDIENCE[key];
    if (!a) return true;
    if (a === 'platform') return platform;
    if (a === 'firm') return platform || kind === 'FIRM' || advanced;
    return advanced;
  };
  // 1.42.0: an advanced or firm screen not listed for this person still opens when a link leads there (a set-up step, a
  // problem): nothing is out of reach except the platform's own screens.
  const opens = (key: string) => sees(key) || (known && SCREEN_AUDIENCE[key] !== 'platform');
  return { platform, advanced, kind, known, sees, opens, org: (me?.tenant?.name as string | undefined) ?? '' };
}

export function useAudience() {
  const [me, err] = useMeOrError();
  return audienceOf(me, !me && !!err);
}
