"""Release check (1.6.0): the rules that let several AI agents and people work on one repository safely.

Each test builds a small throw-away repository layout and proves one rule: one version everywhere, a version above
the base branch, a CHANGELOG entry naming the agent, unique migration numbers above the base branch's, and unique
decision (DEC) and work-item (MW) IDs.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location('release_check', Path(__file__).resolve().parents[1] / 'release_check.py')
rc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rc)


def repo(root: Path, version='1.6.0', changelog=None, migrations=('001_a.sql', '002_b.sql'), decisions=None, gaps=None, lock=None):
    (root / 'backend' / 'sql').mkdir(parents=True)
    (root / 'ui').mkdir()
    (root / 'docs').mkdir()
    (root / 'VERSION').write_text(version + '\n')
    (root / 'backend' / 'pyproject.toml').write_text(f'[project]\nname = "x"\nversion = "{version}"\n')
    (root / 'ui' / 'package.json').write_text(json.dumps({'name': 'x', 'version': version}))
    lv = lock or version
    (root / 'ui' / 'package-lock.json').write_text(json.dumps({'name': 'x', 'version': lv, 'packages': {'': {'name': 'x', 'version': lv}}}))
    for m in migrations:
        (root / 'backend' / 'sql' / m).write_text('-- x\n')
    (root / 'CHANGELOG.md').write_text(changelog if changelog is not None else
                                       f'# Changelog\n\n## [{version}] · 2026-12-05 · Agent: Claude\n- something\n')
    (root / 'docs' / 'DECISIONS.md').write_text(decisions if decisions is not None else '## DEC-1 · a\n## DEC-2 · b\n| DEC-3 | x |\n')
    (root / 'docs' / 'GAP_REGISTER.md').write_text(gaps if gaps is not None else '| MW-1 | a | DONE |\n| MW-2 | b | DONE |\n')
    return root


class ReleaseCheck(unittest.TestCase):
    def check(self, base=None, **kw):
        with tempfile.TemporaryDirectory() as d:
            return rc.problems(repo(Path(d), **kw), base)

    def test_a_clean_release_passes(self):
        self.assertEqual(self.check(), [])
        self.assertEqual(self.check(base={'version': '1.5.0', 'migrations': {'001_a.sql'}}), [])

    def test_one_version_everywhere(self):
        self.assertTrue(any('package-lock' in p for p in self.check(lock='1.5.0')))

    def test_version_must_be_above_the_base_branch(self):
        out = self.check(base={'version': '1.6.0', 'migrations': set()})
        self.assertTrue(any('above' in p and '1.6.0' in p for p in out), out)
        self.assertTrue(any('above' in p for p in self.check(base={'version': '1.10.0', 'migrations': set()})), 'numeric, not text, order')

    def test_changelog_entry_names_the_agent(self):
        self.assertTrue(any('CHANGELOG' in p for p in self.check(changelog='# Changelog\n\n## [1.5.0] · 2026-12-04 · Agent: Claude\n')))
        self.assertTrue(any('Agent' in p for p in self.check(changelog='# Changelog\n\n## [1.6.0] · 2026-12-05\n- x\n')))

    def test_migration_numbers_are_unique_and_new_ones_come_after_the_base(self):
        self.assertTrue(any('002' in p for p in self.check(migrations=('001_a.sql', '002_b.sql', '002_c.sql'))))
        out = self.check(migrations=('001_a.sql', '003_new.sql', '002_b.sql'), base={'version': '1.5.0', 'migrations': {'001_a.sql', '003_main.sql'}})
        self.assertTrue(any('003_new.sql' in p for p in out), out)

    def test_decision_and_work_item_ids_are_unique(self):
        self.assertTrue(any('DEC-2' in p for p in self.check(decisions='## DEC-1 · a\n## DEC-2 · b\n## DEC-2 · again\n')))
        self.assertTrue(any('MW-2' in p for p in self.check(gaps='| MW-1 | a |\n| MW-2 | b |\n| MW-2 | c |\n')))


if __name__ == '__main__':
    unittest.main()


class HeaderRule(unittest.TestCase):
    def test_a_backend_file_without_must_never_is_named(self):
        """CR-29 (1.27.0): the header rule is checked file by file (and main() fails on any)."""
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / 'backend' / 'src' / 'pkg'
            src.mkdir(parents=True)
            (src / '__init__.py').write_text('')
            (src / 'good.py').write_text('"""Good.\n\nMust never: lie.\n"""\n')
            (src / 'bad.py').write_text('"""Bad: no rule."""\n')
            self.assertEqual(rc.header_gaps(Path(d)), ['backend/src/pkg/bad.py'])
