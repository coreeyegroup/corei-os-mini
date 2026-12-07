"""Optional separate intelligence-engine service (1.26.0, CR-34): `python -m corei_os_mini.intel.service`.

Why it exists: the feature store and the trading cycle (stages 2–7 on each closed bar) run inside the API process by
default. On a busy workstation a long cycle competes with screens and order handling. This entry point runs the same
loop as its own systemd service (corei-os-mini-intel), so the two can be scaled, restarted and watched separately.
Purpose: run intel.engine.run_forever() alone; the shared lease (md_leases 'intelligence-engine') guarantees one engine.
Must never: run a cycle while another engine holds the lease; be on by default (deploy-workstation installs the unit
disabled; COREI_INTEL_SERVICE=on in workstation.env enables it and sets COREI_INTEL=off for the API).
Dependencies: intel.engine, md.lease. Consumers: systemd (corei-os-mini-intel.service).
Architectural position: process entry point, operations.
"""
from __future__ import annotations

import asyncio
import logging

from . import engine


def main() -> None:
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s %(message)s')
    asyncio.run(engine.run_forever())


if __name__ == '__main__':
    main()
