"""Market-data resilience (Phase 2c, release 1.11.0): ranked failover, outlier guard, freeze, sequenced streams.

Why it exists: a price that is late, frozen or wrong is worse than no price — orders priced on it lose money. These
tests prove the pure decision rules (no database): which of N ranked sources is active, when a source is set aside
because it disagrees with its peers, when trading on an instrument freezes because no source is healthy, and how a
sequenced stream detects a gap and asks for a fresh snapshot instead of trading on a broken book.
"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from corei_os_mini.md import failover, stream

T0 = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)


def src(code, rank, healthy=True, mid=1.0800, unhealthy_for=0, healthy_for=600):
    return failover.Source(plan_id=code, code=code, rank=rank, healthy=healthy, mid=mid,
                           unhealthy_since=T0 - timedelta(seconds=unhealthy_for) if not healthy else None,
                           healthy_since=T0 - timedelta(seconds=healthy_for) if healthy else None)


class Failover(unittest.TestCase):
    def decide(self, active, sources, frozen=False):
        return failover.decide(active, sources, T0, switch_after=30, restore_after=300, max_deviation_bp=50, frozen=frozen)

    def test_stays_on_a_healthy_active_source(self):
        d = self.decide('A', [src('A', 1), src('B', 2)])
        self.assertEqual((d.active, d.kind, d.frozen), ('A', None, False))

    def test_switches_to_the_best_ranked_healthy_source_after_the_delay(self):
        self.assertEqual(self.decide('A', [src('A', 1, healthy=False, unhealthy_for=10), src('B', 2), src('C', 3)]).kind, None, 'not yet: hysteresis')
        d = self.decide('A', [src('A', 1, healthy=False, unhealthy_for=40), src('C', 3), src('B', 2)])
        self.assertEqual((d.active, d.kind), ('B', 'FEED_SWITCH'))

    def test_restores_the_better_source_only_after_it_stays_healthy(self):
        self.assertEqual(self.decide('B', [src('A', 1, healthy_for=60), src('B', 2)]).active, 'B')
        d = self.decide('B', [src('A', 1, healthy_for=400), src('B', 2)])
        self.assertEqual((d.active, d.kind), ('A', 'FEED_RESTORED'))

    def test_an_outlier_is_set_aside_when_peers_agree(self):
        d = self.decide('A', [src('A', 1, mid=1.0900, unhealthy_for=0), src('B', 2, mid=1.0800), src('C', 3, mid=1.0801)])
        self.assertIn('A', d.deviating, '1.09 is ~92 bp from the 1.08 median')
        self.assertEqual(d.active, 'A', 'set aside, then switched after the delay like any unhealthy source')
        later = failover.decide('A', [src('A', 1, mid=1.0900), src('B', 2, mid=1.0800), src('C', 3, mid=1.0801)], T0, switch_after=0,
                                restore_after=300, max_deviation_bp=50)
        self.assertEqual((later.active, later.kind), ('B', 'FEED_SWITCH'))

    def test_two_disagreeing_sources_cannot_tell_who_is_wrong(self):
        d = self.decide('A', [src('A', 1, mid=1.0900), src('B', 2, mid=1.0800)])
        self.assertEqual((d.active, d.deviating, d.disputed), ('A', [], True))

    def test_no_healthy_source_freezes_and_recovery_unfreezes(self):
        d = self.decide('A', [src('A', 1, healthy=False, unhealthy_for=5), src('B', 2, healthy=False, unhealthy_for=5)])
        self.assertEqual((d.frozen, d.kind), (True, 'FEED_FROZEN'))
        again = self.decide('A', [src('A', 1, healthy=False, unhealthy_for=9)], frozen=True)
        self.assertEqual((again.frozen, again.kind), (True, None), 'announced once')
        back = self.decide('A', [src('A', 1, healthy=False), src('B', 2)], frozen=True)
        self.assertEqual((back.frozen, back.kind, back.active), (False, 'FEED_UNFROZEN', 'B'))


class SequencedStream(unittest.TestCase):
    def test_snapshot_then_deltas_in_order(self):
        s = stream.Book(levels=3)
        s.snapshot(10, bids=[(1.08, 5), (1.0799, 3)], asks=[(1.0801, 4)])
        self.assertTrue(s.apply(11, bids=[(1.08, 7)], asks=[]))
        self.assertTrue(s.apply(12, bids=[(1.0799, 0)], asks=[(1.0802, 2)]))   # size 0 removes the level
        self.assertEqual(s.top(), {'bid': 1.08, 'bid_size': 7, 'ask': 1.0801, 'ask_size': 4, 'seq': 12})
        self.assertEqual(s.depth()['bids'], [(1.08, 7)])

    def test_a_gap_stops_the_book_until_a_new_snapshot(self):
        s = stream.Book(levels=5)
        s.snapshot(10, bids=[(100, 1)], asks=[(101, 1)])
        self.assertFalse(s.apply(12, bids=[(100, 2)], asks=[]), 'sequence 11 missing')
        self.assertTrue(s.needs_snapshot)
        self.assertIsNone(s.top(), 'a broken book shows no price')
        self.assertFalse(s.apply(13, bids=[(100, 3)], asks=[]))
        s.snapshot(20, bids=[(100, 9)], asks=[(101, 9)])
        self.assertEqual((s.needs_snapshot, s.top()['bid_size']), (False, 9))
        self.assertTrue(s.apply(21, bids=[], asks=[(101, 1)]))

    def test_stale_and_duplicate_deltas_are_ignored(self):
        s = stream.Book(levels=5)
        s.snapshot(10, bids=[(100, 1)], asks=[(101, 1)])
        self.assertTrue(s.apply(10, bids=[(100, 50)], asks=[]), 'already applied: ignored, not a gap')
        self.assertEqual(s.top()['bid_size'], 1)

    def test_depth_is_kept_to_the_declared_levels_and_crossed_books_are_refused(self):
        s = stream.Book(levels=2)
        s.snapshot(1, bids=[(100, 1), (99, 1), (98, 1)], asks=[(101, 1), (102, 1), (103, 1)])
        self.assertEqual(len(s.depth()['bids']), 2)
        self.assertFalse(s.apply(2, bids=[(102, 1)], asks=[]), 'a bid above the best ask is a broken book')
        self.assertTrue(s.needs_snapshot)


if __name__ == '__main__':
    unittest.main()
