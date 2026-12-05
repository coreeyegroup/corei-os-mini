"""Which price source an instrument trades on (S-2.1, release 1.11.0): ranked failover, outlier guard, freeze.

Why it exists: an instrument can be fed by several sources (a primary broker feed, backups at other brokers, any
provider). Before this module the collector switched between exactly one primary and one backup, could not tell a
source that was alive but wrong, and kept trading when every source had failed. A late, frozen or wrong price is
worse than none: orders priced on it lose money.
Purpose: `decide(active, sources, now, …)` — a pure decision:
  * the healthy set: each source's own health (fresh, not breaching), minus outliers — with three or more priced
    sources, one more than `max_deviation_bp` from their median is set aside; with two that disagree, nobody can tell
    which is wrong, so the disagreement is reported (`disputed`) and nothing is set aside;
  * stay on a healthy active source; move to the best-ranked healthy source when the active one has been unhealthy for
    `switch_after` seconds; return to a better-ranked source only after it has been healthy for `restore_after`
    seconds (no flapping);
  * no healthy source at all → frozen: the pre-trade check refuses orders on the instrument until one recovers.
Must never: read the clock (now is passed), touch the database, or pick an unhealthy source over a healthy one.
Dependencies: none. Consumers: md.collector (feed switching), trading.risk (frozen instruments, via md_feed_state).
Architectural position: market-data domain, pure rules.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from statistics import median


@dataclass(frozen=True)
class Source:
    plan_id: str
    code: str
    rank: int
    healthy: bool
    mid: float | None
    unhealthy_since: datetime | None = None
    healthy_since: datetime | None = None


@dataclass
class Decision:
    active: str | None
    kind: str | None = None            # FEED_SWITCH, FEED_RESTORED, FEED_FROZEN, FEED_UNFROZEN or None (no change)
    frozen: bool = False
    reason: str = ''
    deviating: list[str] = field(default_factory=list)
    disputed: bool = False


def _outliers(sources: list[Source], max_deviation_bp: float) -> tuple[set[str], bool]:
    priced = [s for s in sources if s.healthy and s.mid]
    if len(priced) < 2:
        return set(), False
    mid = median(s.mid for s in priced)
    far = {s.plan_id for s in priced if abs(s.mid - mid) / mid * 10000 > max_deviation_bp}
    if len(priced) == 2:
        spread = abs(priced[0].mid - priced[1].mid) / min(priced[0].mid, priced[1].mid) * 10000
        return set(), spread > max_deviation_bp
    return far, False


def decide(active: str | None, sources: list[Source], now: datetime, *, switch_after: float, restore_after: float,
           max_deviation_bp: float, frozen: bool = False) -> Decision:
    out, disputed = _outliers(sources, max_deviation_bp)
    healthy = sorted((s for s in sources if s.healthy and s.plan_id not in out), key=lambda s: s.rank)
    deviating = sorted(s.code for s in sources if s.plan_id in out)
    by_id = {s.plan_id: s for s in sources}
    if not healthy:
        return Decision(active, 'FEED_FROZEN' if not frozen else None, True, 'no healthy price source', deviating, disputed)
    best = healthy[0]
    if frozen:
        return Decision(best.plan_id, 'FEED_UNFROZEN', False, f'{best.code} is healthy again', deviating, disputed)
    cur = by_id.get(active or '')
    if cur is None:
        return Decision(best.plan_id, 'FEED_SWITCH', False, f'no active source; {best.code} is the best healthy one', deviating, disputed)
    if cur in healthy:
        better = [s for s in healthy if s.rank < cur.rank and s.healthy_since and (now - s.healthy_since).total_seconds() >= restore_after]
        if better:
            return Decision(better[0].plan_id, 'FEED_RESTORED', False, f'{better[0].code} healthy for {restore_after:g} s', deviating, disputed)
        return Decision(cur.plan_id, None, False, '', deviating, disputed)
    since = cur.unhealthy_since or now   # a source just set aside as an outlier counts from now
    if (now - since).total_seconds() >= switch_after:
        why = 'its price is far from its peers' if cur.plan_id in out else f'unhealthy for {switch_after:g} s'
        return Decision(best.plan_id, 'FEED_SWITCH', False, f'{cur.code} {why}; {best.code} takes over', deviating, disputed)
    return Decision(cur.plan_id, None, False, '', deviating, disputed)
