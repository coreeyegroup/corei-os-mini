"""Exact button permissions (AC-03, continued in 1.50.0): every control that asks the server "may I?" names a real route.

Why it exists: a screen shows a control with ctx.may(method, route, fallback). An unknown route answers "not known" and
the broad role flag decides again, silently. A mistyped or renamed route would therefore undo the exact check without
any error.
Purpose: every (method, route) used by ctx.may in ui/src is in the ACTIONS list the shell asks about, and every entry
of ACTIONS is a declared route of the application with a permission.
Must never: need a database or a browser (it reads source files and the route table only).
Dependencies: ui/src/*.tsx, corei_os_mini.access.routes. Consumers: pytest.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from corei_os_mini.access import routes

UI = Path(__file__).resolve().parents[2] / 'ui' / 'src'
PAIR = re.compile(r"\['([A-Z]+)', '(/api/[^']+)'\]")
USE = re.compile(r"\.may\('([A-Z]+)', '(/api/[^']+)'")


class ExactPermissions(unittest.TestCase):
    def test_every_asked_action_is_a_declared_route(self):
        shell = (UI / 'StageShell.tsx').read_text()
        listed = set(PAIR.findall(shell[shell.index('export const ACTIONS'):shell.index('const GROUPS')]))
        self.assertGreaterEqual(len(listed), 40)
        declared = {(r['method'], r['path']): r['permission'] for r in routes.routes_table()}
        unknown = sorted(x for x in listed if x not in declared)
        self.assertEqual(unknown, [], 'ACTIONS names a route the application does not declare: the role flag would decide silently')
        self.assertEqual(sorted(x for x in listed if not declared[x]), [], 'a listed route has no permission')

    def test_every_control_asks_about_a_listed_action(self):
        shell = (UI / 'StageShell.tsx').read_text()
        listed = set(PAIR.findall(shell[shell.index('export const ACTIONS'):shell.index('const GROUPS')]))
        used = {}
        for f in sorted(UI.rglob('*.tsx')):
            for pair in USE.findall(f.read_text()):
                used.setdefault(pair, f.name)
        self.assertGreaterEqual(len(used), 35)
        self.assertEqual({p: f for p, f in used.items() if p not in listed}, {}, 'a control asks about an action the shell never asks the server for')
