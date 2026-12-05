#!/usr/bin/env python3
"""Load test (S-8.5, release 1.14.0): how fast this server stores and reads market data, measured, not guessed.

Why it exists: partitioning, retention and hardware choices should follow measured numbers. This replays synthetic
prices through the collector's own write path (md.store.write: COPY into the day partitions of md_ticks), builds M1
bars with the collector's BarBuilder, then times the reads the screens and backtests use.
Purpose: report ticks stored per second, bars built, and the time of a bars query and a recent-ticks query; then
remove every row it wrote (a random account id that no real account has), so it is safe on the live database.
Must never: touch rows of a real account; leave rows behind; change settings.
Dependencies: the backend package (md.store, md.bars, config_store); COREI_DATABASE_URL (or the workstation env file).
Consumers: the operator; tests/test_operations.py runs it small.
Usage: python3 scripts/load-test.py [--ticks 200000] [--symbols 20]
Architectural position: operations tooling; not part of the running service.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend' / 'src'))
ENV_FILE = Path('/etc/corei-os-mini/workstation.env')


def run(ticks: int = 200_000, symbols: int = 20, batch: int = 5_000) -> dict:
    from corei_os_mini import config_store
    from corei_os_mini.md import store
    from corei_os_mini.md.bars import BarBuilder
    account = uuid4()   # no real account has this id: everything written here is removed at the end
    names = [f'LOADTEST{i:02d}' for i in range(symbols)]
    builders = {n: BarBuilder(['M1']) for n in names}
    price = {n: 1.0 + i / 10 for i, n in enumerate(names)}
    start = datetime.now(timezone.utc) - timedelta(seconds=ticks // max(1, symbols) + 120)
    rows, bars, written, seconds = [], [], 0, 0.0
    try:
        for i in range(ticks):
            n = names[i % symbols]
            price[n] += random.uniform(-0.0005, 0.0005)
            t = start + timedelta(seconds=i // symbols, microseconds=(i % symbols) * 1000)
            bid, ask = round(price[n], 5), round(price[n] + 0.0001, 5)
            rows.append((account, n, None, t, t, i, bid, ask, None, None, False))
            for bar in builders[n].add(t, bid, ask):
                bars.append({**bar, 'account_id': account, 'broker_symbol': n})
            if len(rows) >= batch or i == ticks - 1:
                began = time.perf_counter()
                store.write({'ticks': rows, 'bars': bars})
                seconds += time.perf_counter() - began
                written += len(rows)
                rows, bars = [], []
        began = time.perf_counter()
        got = store.bars(account, names[0], 'M1', 500)
        bars_ms = (time.perf_counter() - began) * 1000
        began = time.perf_counter()
        recent = store.ticks(account, names[0], seconds=3600, limit=3000)
        ticks_ms = (time.perf_counter() - began) * 1000
    finally:
        with config_store.transaction('delete') as db:
            for table in ('md_ticks', 'md_bars', 'md_latest'):
                db.execute(f'DELETE FROM {table} WHERE account_id=%s', (account,))  # noqa: S608 - fixed names
            left = sum(db.execute(f'SELECT count(*) AS n FROM {t} WHERE account_id=%s', (account,)).fetchone()['n']  # noqa: S608
                       for t in ('md_ticks', 'md_bars', 'md_latest'))
    return {'ticks': written, 'symbols': symbols, 'store_seconds': round(seconds, 3),
            'ingest_per_second': round(written / seconds) if seconds else 0, 'bars_read': len(got), 'bars_query_ms': round(bars_ms, 2) or 0.01,
            'recent_ticks_read': len(recent), 'recent_ticks_query_ms': round(ticks_ms, 2), 'left_behind': left}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--ticks', type=int, default=200_000)
    parser.add_argument('--symbols', type=int, default=20)
    args = parser.parse_args()
    if not os.getenv('COREI_DATABASE_URL') and ENV_FILE.is_file():
        for line in ENV_FILE.read_text().splitlines():
            if line.startswith('COREI_DATABASE_URL='):
                os.environ['COREI_DATABASE_URL'] = line.split('=', 1)[1].strip()
    print(json.dumps(run(args.ticks, args.symbols), indent=2))


if __name__ == '__main__':
    # 1.14.1: run with the platform's own Python (it has the database and crypto libraries), whatever python3 started us.
    _venv = Path(__file__).resolve().parents[1] / '.venv-workstation' / 'bin' / 'python'
    if _venv.exists() and Path(sys.prefix).resolve() != _venv.parents[1].resolve() and not os.environ.get('COREI_REEXEC'):
        os.environ['COREI_REEXEC'] = '1'   # once: never loop if that Python is not a real virtual environment
        os.execv(str(_venv), [str(_venv), str(Path(__file__).resolve()), *sys.argv[1:]])
    main()
