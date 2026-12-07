"""Risk explain (1.28.0, R15): every gate decision in plain words, with its figures and what to do.

Why it exists: refusals were codes ("MAX_DAILY_LOSS: loss today 812 > limit 800 (account)") that a retail trader
cannot act on. Each reason now becomes a sentence: what was checked, the figure, the limit and its scope, and the
fix. The code stays first in the stored reasons (audit and API unchanged).
Purpose: sentence(reason, inputs) and explain(decision) → text; HINTS per code.
Must never: invent a figure (only what the reason or the inputs carry); hide a reason; give financial advice.
Dependencies: trading.risk (PLAIN words). Consumers: trading.risk.check (stored explain), trading_api, UI.
Architectural position: Stage 5, presentation of the gate.
"""
from __future__ import annotations

import re

HINTS = {
    'KILL_SWITCH': 'A person stopped new orders here. Ask a Risk approver to release it in Risk › Trading states.',
    'STATE_REDUCING': 'Only orders that make a position smaller can go now. Close or reduce, or wait for the state to be released.',
    'STATE_HALTED': 'No new orders can go now. A Risk approver releases it in Risk › Trading states.',
    'STATE_FLATTEN': 'Positions here are being closed. New orders wait until it is released.',
    'NO_TRADE_WINDOW': 'Orders that add risk wait until the window ends; closing orders still go.',
    'EVENT_WINDOW': 'A high-impact event is close. Orders that add risk wait until the window passes.',
    'SQUARE_OFF': 'The square-off time has passed for today; only closing orders go.',
    'NO_PRICE': 'There is no live price. Check Market data › Sources for this instrument.',
    'STALE_PRICE': 'The last price is too old. Check that the feed is running (Market data › Sources).',
    'MARKET_CLOSED': 'The market is closed now. The order can go when it opens.',
    'VALUATION_INCOMPLETE': 'Some holdings cannot be valued (no price or no FX rate), so limits cannot be checked safely.',
    'FX_RATE_MISSING': 'Add or collect the currency pair that converts this price to the account currency.',
    'QUANTITY_STEP': 'Use a quantity that is a multiple of the instrument\'s quantity step.',
    'ORDER_SENDING_OFF': 'Order sending is off for this environment (Setup › Order sending).',
    'EQUITY_NOT_POSITIVE': 'Equity is zero or negative, so margin, leverage and VaR cannot be checked.',
    'VAR_UNAVAILABLE': 'VaR needs enough shared price history for every held instrument.',
    'PRICE_FEED_FROZEN': 'No healthy price source for this instrument; new risk waits until one recovers.',
    'MAX_SPREAD_PCT': 'The spread is wider than allowed; wait for a tighter market or use a limit order.',
    'MIN_SECONDS_BETWEEN_TRADES': 'A cool-down is set between orders; try again after it.',
    'RISK_SYSTEM_DEGRADED': 'The risk monitor is behind, so new risk waits (owner setting). Check Risk › Health; closing orders still go.',
    'RISK_PER_TRADE_NO_STOP': 'Add a stop-loss to the order so the loss to the stop can be measured against the risk-per-trade limit.',
    'EVENT_CHECK_UNAVAILABLE': 'The economic calendar could not be read, so the event window cannot be confirmed clear.',
    'MAX_LOSING_STREAK': 'Several losses in a row today stopped new risk; take a pause or ask a Risk approver.',
}
_LIMIT = re.compile(r'^(?P<kind>MAX_[A-Z_]+|MIN_[A-Z_]+): (?P<what>.*?) (?P<value>-?[0-9.]+(?:E[-+]?[0-9]+)?) (?:>=|[><]) limit (?P<limit>[0-9.]+) \((?P<scope>[a-z ]+)\)')


def _fix(kind: str) -> str:
    if kind in HINTS:
        return HINTS[kind]
    if kind in ('MAX_DAILY_LOSS', 'MAX_DRAWDOWN_PCT'):
        return 'New risk stops until the loss limit resets (next trading day) or a Risk approver changes it; closing orders still go.'
    if kind.startswith('MAX_'):
        return 'Use a smaller size, close something first, or ask a Risk approver to review the limit.'
    return 'Ask a Risk approver.'


def sentence(reason: str) -> str:
    from ..trading.risk import PLAIN, UNITS
    m = _LIMIT.match(reason)
    if m:
        kind = m['kind']
        plain = PLAIN.get(kind, kind.lower().replace('_', ' '))
        unit = UNITS.get(kind, '')
        word = 'below' if kind.startswith('MIN_') else 'above'
        return (f"The {plain} would be {m['value']} {unit}, {word} the {m['scope']} limit of {m['limit']} {unit}. "
                f"{_fix(kind)}").replace('  ', ' ')
    code = reason.split(':', 1)[0].strip()
    base = re.sub(r'_(DEMO|LIVE|PAPER|FIRM|ACCOUNT|STRATEGY|INSTRUMENT|DEPLOYMENT|DESK|BROKER|USER)$', '', code)
    detail = reason.split(':', 1)[1].strip() if ':' in reason else ''
    text = detail[:1].upper() + detail[1:] if detail else code.replace('_', ' ').capitalize()
    return f"{text.rstrip('.')}. {_fix(base)}"


def explain(approved: bool, reasons: list[str], quantity=None, requested=None, soft: list[str] | None = None) -> str:
    if approved:
        out = 'Approved: every check passed.'
        if requested is not None and quantity is not None and str(quantity) != str(requested):
            out = f'Approved at {quantity} instead of {requested}: the size was reduced to stay inside the risk budget.'
        if soft:
            out += ' Warnings: ' + ' '.join(sentence(r) for r in soft)
        return out
    head = 'Refused: ' if len(reasons) == 1 else f'Refused for {len(reasons)} reasons: '
    return head + ' '.join(f'({i + 1}) {sentence(r)}' if len(reasons) > 1 else sentence(r) for i, r in enumerate(reasons))
