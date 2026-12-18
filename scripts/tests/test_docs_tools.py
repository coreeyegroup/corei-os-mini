"""The manual's tools (1.44.0, DEC-208): the reference is generated from the code; the status never fails; every page has a
unique id, a known audience and a left-bar item for every page of a screen."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import docs_status  # noqa: E402


class DocsTools(unittest.TestCase):
    def test_pages_have_unique_ids_and_known_audiences(self):
        ids = {}
        for path, head in docs_status.pages():
            self.assertNotIn(head['id'], ids, f"{path} repeats id {head['id']} (also {ids.get(head['id'])})")
            ids[head['id']] = path
            aud = head.get('audience') or 'everyone'
            for a in (aud if isinstance(aud, list) else [aud]):
                self.assertIn(a, ('everyone', 'platform', 'firm', 'individual'), path)
        self.assertIn('start-here', ids)
        views = {h.get('view') for _, h in docs_status.pages() if h.get('view')}
        rail = ['Overview', 'Command', 'My Workspaces', 'Market data', 'Intelligence', 'Option chain', 'Signals', 'Cockpit', 'Strategies',
                'Strategy Studio', 'Risk', 'Portfolio', 'Execution', 'Post-trade', 'Flow', 'Operations', 'Configuration', 'Access', 'Infrastructure', 'Settings']
        self.assertEqual([v for v in rail if v not in views], [], 'every left-bar item has a page')

    def test_status_never_fails_and_marks_generated_pages(self):
        out = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'docs_status.py')], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn('docs status:', out.stdout)
        st = json.loads((ROOT / 'docs' / 'manual' / 'STATUS.json').read_text())
        self.assertEqual(st['pages']['ref-formulas']['status'], 'generated')
        self.assertIn(st['pages']['start-here']['status'], ('current', 'review', 'unknown'))

    def test_generate_check_only_reports(self):
        out = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'docs_generate.py'), '--check'], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn('docs reference:', out.stdout)


if __name__ == '__main__':
    unittest.main()
