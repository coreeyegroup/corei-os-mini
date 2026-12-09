/**
 * One instrument source as a single select value: "<account id>|<broker symbol>" (1.36.1).
 *
 * Why it exists: Upstox broker symbols themselves contain "|" (NSE_INDEX|Nifty Bank, NSE_FO|58872). Screens split the
 * value with split('|') and kept only the part before the symbol's own "|", so every Indian instrument asked the
 * server for bars of "NSE_INDEX" and showed "There are no stored bars".
 * Purpose: joinSource / splitSource, splitting only at the first "|" (an account id never contains one).
 * Must never: change the symbol text or guess an account.
 * Consumers: Strategy library, Signal library, Market data, Quick start, Execution workspace, Trading views, extras.
 */
export function joinSource(accountId: string, brokerSymbol: string): string {
  return `${accountId}|${brokerSymbol}`;
}

export function splitSource(value: unknown): [string, string] {
  const v = String(value ?? '');
  const i = v.indexOf('|');
  return i < 0 ? [v, ''] : [v.slice(0, i), v.slice(i + 1)];
}
