"""A sequenced order book from a streaming feed (S-2.3 / S-2.4, release 1.11.0): snapshot, deltas, gap → resnapshot.

Why it exists: streaming feeds (broker WebSockets, exchange depth, crypto venues) send a snapshot and then numbered
changes. A lost or out-of-order change leaves the local book wrong without any error — and a wrong book prices
orders. Every streaming adapter keeps its books through this one class, so the rule is the same for all of them.
Purpose: `Book.snapshot(seq, bids, asks)` replaces the book; `Book.apply(seq, bids, asks)` applies the next change
(size 0 removes a level). A change already applied is ignored; a missing sequence number or a crossed book marks the
book broken (`needs_snapshot`) and it shows no price until a fresh snapshot arrives. Depth is kept to the levels
the adapter declares (Capabilities.depth_levels).
Must never: show a price from a broken book, guess a missing change, or read the clock.
Dependencies: none. Consumers: streaming market-data adapters (md.collector workers), the depth view.
Architectural position: market-data domain, pure state.
"""
from __future__ import annotations


class Book:
    def __init__(self, levels: int):
        self.levels = max(1, int(levels))
        self.bids: dict = {}
        self.asks: dict = {}
        self.seq: int | None = None
        self.needs_snapshot = True

    def _trim(self) -> None:
        self.bids = dict(sorted(self.bids.items(), key=lambda x: x[0], reverse=True)[:self.levels])
        self.asks = dict(sorted(self.asks.items(), key=lambda x: x[0])[:self.levels])

    @staticmethod
    def _merge(side: dict, changes) -> None:
        for price, size in changes:
            if size:
                side[price] = size
            else:
                side.pop(price, None)

    def snapshot(self, seq: int, bids, asks) -> None:
        self.bids, self.asks = {p: s for p, s in bids if s}, {p: s for p, s in asks if s}
        self._trim()
        self.seq, self.needs_snapshot = seq, False

    def apply(self, seq: int, bids, asks) -> bool:
        """True when the change was applied (or was already applied); False when the book is broken."""
        if self.needs_snapshot or self.seq is None:
            return False
        if seq <= self.seq:
            return True
        if seq != self.seq + 1:
            self.needs_snapshot = True
            return False
        self._merge(self.bids, bids)
        self._merge(self.asks, asks)
        if self.bids and self.asks and max(self.bids) >= min(self.asks):
            self.needs_snapshot = True
            return False
        self._trim()
        self.seq = seq
        return True

    def top(self) -> dict | None:
        if self.needs_snapshot or not self.bids or not self.asks:
            return None
        bid, ask = max(self.bids), min(self.asks)
        return {'bid': bid, 'bid_size': self.bids[bid], 'ask': ask, 'ask_size': self.asks[ask], 'seq': self.seq}

    def depth(self) -> dict:
        return {'bids': sorted(self.bids.items(), key=lambda x: x[0], reverse=True), 'asks': sorted(self.asks.items(), key=lambda x: x[0]),
                'seq': self.seq, 'broken': self.needs_snapshot}
