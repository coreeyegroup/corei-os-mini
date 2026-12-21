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

    def test_thin_pages_never_count_as_current_and_the_standard_pages_are_detailed(self):
        """1.45.0: a page that only repeats the screen's hints is "thin"; Signals and Signal cockpit set the standard."""
        by_id = {h['id']: p for p, h in docs_status.pages()}
        for pid in ('page-signals', 'page-cockpit'):
            sections, thin = docs_status.depth(by_id[pid])
            self.assertGreater(sections, 5, pid)
            self.assertEqual(thin, 0, f'{pid}: every section is explained')
        st = docs_status.status()
        for pid, path in by_id.items():
            if st[pid].get('sections') is not None and st[pid]['thin']:
                self.assertNotEqual(st[pid]['status'], 'current', pid)

    def test_every_on_screen_section_of_the_standard_pages_is_described(self):
        import re
        sys.path.insert(0, str(ROOT / 'backend' / 'src'))
        import docs_generate
        found, _ = docs_generate.screen_sections()
        by_id = {h['id']: p.read_text() for p, h in docs_status.pages()}
        for view, pid in (('Signals', 'page-signals'), ('Cockpit', 'page-cockpit')):
            anchors = set(re.findall(r'^#{2,4} .*?\{#([\w-]+)\}\s*$', by_id[pid], re.M))
            self.assertEqual([s[0] for s in found[view] if s[0] not in anchors], [], view)

    def test_generate_check_only_reports(self):
        out = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'docs_generate.py'), '--check'], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn('docs reference:', out.stdout)


if __name__ == '__main__':
    unittest.main()
