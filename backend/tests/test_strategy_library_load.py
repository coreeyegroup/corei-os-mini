"""Loading the strategy library from several threads at once (1.35.2).

Why it exists: on the live server two background tasks loaded the library at the same moment after a restart; one saw a
half-filled registry, signal_library.LIBRARY kept that half copy, and formulas such as SUPERTREND and TSMOM answered
"Unknown study" until the next restart.
Purpose: start a fresh interpreter, slow each family-module import down so the race is certain, let one thread start
loading and seven more read the library while it is part-way through, and require every thread to see all of it.
Must never: share state with other tests (it runs in its own interpreter) or need a database.
Dependencies: corei_os_mini.trading.strategy_lib, corei_os_mini.trading.signal_library.
Consumers: pytest.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap

_SCRIPT = textwrap.dedent("""
    import importlib, json, threading, time
    from corei_os_mini.trading import strategy_lib as sl
    real = importlib.import_module
    def slow(name, *a, **k):
        if name.startswith('corei_os_mini.trading.strategy_lib.'):
            time.sleep(0.05)
        return real(name, *a, **k)
    sl.importlib.import_module = slow
    from corei_os_mini.trading import signal_library as s
    seen = []
    def reader(i):
        if i % 2:
            seen.append(['registry', len(sl._ensure()), 'SUPERTREND' in sl._ensure()])
        else:
            seen.append(['library', len(s.LIBRARY), 'TSMOM' in s.LIBRARY])
    threads = [threading.Thread(target=reader, args=(i,)) for i in range(8)]
    threads[0].start()
    time.sleep(0.12)                 # the first reader is now part-way through loading the family modules
    [t.start() for t in threads[1:]]
    [t.join() for t in threads]
    seen.append(['after', len(s.LIBRARY), len(sl.REGISTRY)])
    print(json.dumps(seen))
""")


def test_concurrent_first_use_sees_the_whole_library():
    env = dict(os.environ)
    out = subprocess.run([sys.executable, '-c', _SCRIPT], capture_output=True, text=True, timeout=120, env=env)
    assert out.returncode == 0, out.stderr
    seen = json.loads(out.stdout.strip().splitlines()[-1])
    full = seen[-1][2]
    assert full >= 100
    for who, n, has in seen[:-1]:
        assert (n, has) == (full, True), f'{who} saw {n} of {full} formulas'
    assert seen[-1][1] == full
