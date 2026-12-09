"""Density rule D (1.36.0, DEC-187): the workstation's stylesheets and screens keep readable type (11 px floor) and tight
spacing (no box padding or gap of 12 px or more outside structural offsets), and field hints are not captions."""
from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('check_density', ROOT / 'scripts' / 'check_density.py')
cd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cd)  # type: ignore[union-attr]


class Density(unittest.TestCase):
    def test_the_workstation_meets_the_density_rule(self):
        self.assertEqual(cd.check(ROOT / 'ui' / 'src'), [])

    def test_breaches_are_reported(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / 'a.css').write_text('.x { font-size: 10px; padding: 16px; }\n.y { font-size: .8em; gap: 4px; }\n.ok { font-size: max(11px, .8em); padding: 8px; }\n'
                                     '.sb-row { padding: 0 8px 0 20px; }\n')
            (p / 'B.tsx').write_text('const s = { fontSize: 9 };\n')
            out = cd.check(p)
        self.assertEqual(len(out), 4, out)
        self.assertTrue(any('10px is below 11' in o for o in out))
        self.assertTrue(any('padding 16px' in o for o in out))
        self.assertTrue(any('.8em can fall below' in o for o in out))
        self.assertTrue(any('inline font size 9' in o for o in out))


if __name__ == '__main__':
    unittest.main()
