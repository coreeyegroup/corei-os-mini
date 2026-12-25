"""The pre-trade checks every route to an order shares (1.47.0, DEC-211; audit D11, common part).

Why it exists: price age, spread, market hours and event windows were checked for the strategy runtime's signals only
(trading/signals.py). A cockpit plan — approved by a person or placed by AUTO — reached the order engine without them,
so the same instrument at the same moment could be refused on one route and placed on the other.
Purpose: common(...) returns the reasons, in fixed order and wording, that no new risk should be decided now:
  NO_PRICE, STALE_PRICE (Trading settings › max quote age), SPREAD_TOO_WIDE (% of ATR), MARKET_CLOSED (sessions,
  holidays, instrument hours), EVENT_RISK / EVENT_CHECK_UNAVAILABLE (when "block on event" is on).
Route-specific checks stay with their route (a signal's strength and duplicates; a plan's validity, bar age and watch).
The order engine's own risk check (trading/risk.py) still runs for every order, and again before a broker order is sent.
Must never: place or change an order; use the machine clock (the caller passes `now`); treat an unreadable calendar as
"no events".
Dependencies: md.markets, trading.reference, intel.engine and workspace (calendar). Consumers: signals.validate,
cockpit.admit.
Architectural position: Stage 4–5 decision checks, shared by the strategy runtime and the cockpit.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from ..md import markets
from .common import D


def common(db, *, q: dict | None, now: datetime, cfg: dict, market: str | None, platform: str, asset_class: str, instrument_id,
           symbol: str, base_currency: str | None, quote_currency: str | None, atr=None) -> list[str]:
    reasons: list[str] = []
    if q is None:
        reasons.append('NO_PRICE: no live price for this instrument')
    else:
        age = (now - q['received_at']).total_seconds()
        if age > int(cfg['max_quote_age_seconds']):
            reasons.append(f"STALE_PRICE: the last price is {age:.0f} s old (limit {cfg['max_quote_age_seconds']} s)")
        atr = D(atr)
        if atr is not None and atr.is_finite() and atr > 0:
            spread = (D(q['ask']) - D(q['bid'])) * 100
            limit = D(cfg['max_spread_atr_pct'])
            if spread > atr * limit:
                reasons.append(f"SPREAD_TOO_WIDE: spread is {spread / atr:.4g}% of ATR (limit {limit.normalize()}%)")
    code = markets.market_for(market, q['broker_symbol'] if q else '', platform or '', asset_class or '')
    from . import reference   # 1.26.0 (CR-21): an exchange holiday is a closed market for a signal too
    if not reference.is_open(db, code, now, instrument_id):
        reasons.append(f'MARKET_CLOSED: {code} is closed')
    if cfg.get('block_on_event'):
        from ..intel import engine as intel_engine, workspace
        try:
            window = int(intel_engine.settings().get('event_window_minutes') or 30)   # Market intelligence › Engine settings
            near = workspace.event_risk(symbol, base_currency, quote_currency, now, window,
                                        workspace.events(now - timedelta(minutes=window), now + timedelta(minutes=window)), code)
        except Exception as exc:  # noqa: BLE001 - 0.76.0: an unreadable calendar is unknown evidence, not "no events"
            near = None
            reasons.append(f'EVENT_CHECK_UNAVAILABLE: the economic calendar could not be read ({type(exc).__name__}); '
                           'block-on-event cannot be confirmed')
        if near:
            reasons.append('EVENT_RISK: ' + ', '.join(f"{e['currency']} {e['title']}" for e in near)[:200])
    return reasons
