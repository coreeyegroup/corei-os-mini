#!/usr/bin/env python3
"""Release check (1.6.0): the rules that let several AI agents and people change one repository safely.

Why it exists: two agents have released the same version number twice (0.90.0 against 0.89.1, 1.4.0 against 1.4.0).
Each time, one release was renumbered by hand at merge, and some releases left no decision, gap or changelog record.
This check turns the collaboration rules in AGENTS.md into a CI failure, so a pull request cannot merge without them.
Purpose: on every pull request (and locally), report each broken rule:
  1. one version in VERSION, backend/pyproject.toml, ui/package.json and both places in ui/package-lock.json;
  2. with a base branch: the version is strictly above the base branch's version (numeric comparison);
  3. CHANGELOG.md has an entry for the version whose heading names the agent ("## [x.y.z] · date · Agent: name");
  4. migration files (backend/sql/NNN_*.sql) have unique numbers, and migrations new in this branch are numbered
     above every migration on the base branch, so two branches cannot both add 075;
  5. decision IDs (DEC-n) and work-item IDs (MW-n) are defined once.
  6. (1.27.0, CR-29) every backend source file's header (first 60 lines) has a "Must never" line — the AGENTS.md
     header rule; reported as a note in 1.25.0 and 1.26.0, a failure since 1.27.0.
Must never: change a file, reach the network, or pass when a rule is broken.
Usage: python scripts/release_check.py [--base <git ref, e.g. origin/main>]. Exit 1 with one line per problem.
Dependencies: Python standard library and git (only with --base). Consumers: CI (.github/workflows), agents before a PR.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tomllib
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION_RE = re.compile(r'^\d+\.\d+\.\d+$')
MIGRATION_RE = re.compile(r'^(\d{3})_[A-Za-z0-9_]+\.sql$')


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in version.split('.'))


def versions(root: Path) -> dict[str, str]:
    lock = json.loads((root / 'ui' / 'package-lock.json').read_text())
    return {
        'VERSION': (root / 'VERSION').read_text().strip(),
        'backend/pyproject.toml': tomllib.loads((root / 'backend' / 'pyproject.toml').read_text())['project']['version'],
        'ui/package.json': json.loads((root / 'ui' / 'package.json').read_text())['version'],
        'ui/package-lock.json': lock.get('version'),
        'ui/package-lock.json (packages."")': lock.get('packages', {}).get('', {}).get('version'),
    }


def migrations(root: Path) -> list[str]:
    return sorted(p.name for p in (root / 'backend' / 'sql').glob('*.sql'))


def problems(root: Path, base: dict | None = None) -> list[str]:
    """Every broken rule as one line. `base`: {'version': str, 'migrations': set of file names} of the base branch."""
    out: list[str] = []
    found = versions(root)
    version = found['VERSION']
    if not VERSION_RE.match(version):
        out.append(f'VERSION {version!r} is not MAJOR.MINOR.PATCH')
        return out
    for where, v in found.items():
        if v != version:
            out.append(f'{where} says {v}, VERSION says {version}: bump every version file together')
    if base and base.get('version') and VERSION_RE.match(base['version']) and _key(version) <= _key(base['version']):
        out.append(f'version {version} must be above the base branch ({base["version"]}): merge the latest main, then take the next free version')
    changelog = (root / 'CHANGELOG.md').read_text() if (root / 'CHANGELOG.md').exists() else ''
    heading = next((line for line in changelog.splitlines() if line.startswith(f'## [{version}]')), None)
    if heading is None:
        out.append(f'CHANGELOG.md has no "## [{version}] · YYYY-MM-DD · Agent: <name>" entry')
    elif not re.search(r'Agent:\s*\S', heading):
        out.append(f'CHANGELOG.md entry for {version} does not name the agent ("· Agent: <name>")')
    names = migrations(root)
    numbers = Counter(m.group(1) for n in names if (m := MIGRATION_RE.match(n)))
    for n in names:
        if not MIGRATION_RE.match(n):
            out.append(f'backend/sql/{n} is not named NNN_words.sql')
    for number, count in sorted(numbers.items()):
        if count > 1:
            out.append(f'migration number {number} is used {count} times: renumber yours to the next free number')
    if base and base.get('migrations') is not None:
        top = max((int(MIGRATION_RE.match(n).group(1)) for n in base['migrations'] if MIGRATION_RE.match(n)), default=0)
        for n in names:
            m = MIGRATION_RE.match(n)
            if m and n not in base['migrations'] and int(m.group(1)) <= top:
                out.append(f'backend/sql/{n} is new but not above the base branch\'s last migration ({top:03d}): renumber it')
    decisions = (root / 'docs' / 'DECISIONS.md').read_text()
    dec = Counter(re.findall(r'^(?:## |\| )(DEC-\d+)\b', decisions, flags=re.M))
    out += [f'{d} is defined {c} times in docs/DECISIONS.md: take the next free number' for d, c in sorted(dec.items()) if c > 1]
    gaps = (root / 'docs' / 'GAP_REGISTER.md').read_text()
    mw = Counter(re.findall(r'^\| (MW-\d+) \|', gaps, flags=re.M))
    out += [f'{w} is defined {c} times in docs/GAP_REGISTER.md: take the next free number' for w, c in sorted(mw.items()) if c > 1]
    return out


def base_facts(ref: str) -> dict:
    """The base branch's version and migration file names, read with git (nothing is checked out)."""
    show = subprocess.run(['git', 'show', f'{ref}:VERSION'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    files = subprocess.run(['git', 'ls-tree', '--name-only', f'{ref}:backend/sql'], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return {'version': show, 'migrations': {f for f in files.split() if f.endswith('.sql')}}


def header_gaps(root: Path) -> list[str]:
    """Backend source files whose first 60 lines have no "must never" (the AGENTS.md header rule)."""
    src = root / 'backend' / 'src'
    return sorted(str(p.relative_to(root)) for p in src.rglob('*.py')
                  if p.name != '__init__.py' and 'must never' not in '\n'.join(p.read_text(errors='replace').splitlines()[:60]).lower())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--base', help='git ref of the branch this will merge into, e.g. origin/main')
    args = parser.parse_args(argv)
    base = base_facts(args.base) if args.base else None
    found = problems(ROOT, base)
    for p in found:
        print(f'release check: {p}')
    for g in header_gaps(ROOT):   # 1.27.0 (CR-29): a failure — every backend file states what it must never do
        found.append(f'{g}: its header has no "Must never:" line (AGENTS.md header rule)')
        print(f'release check: {found[-1]}')
    if not found:
        print(f"release check: OK ({versions(ROOT)['VERSION']}" + (f", base {base['version']})" if base else ')'))
    docs_report()
    return 1 if found else 0


def docs_report() -> None:
    """1.44.0 (DEC-208): the manual's state, as information only — it never changes the result of the release check.
    Update the pages it names (or let the nightly documentation run do it): see docs/manual/README.md."""
    for script, args in (('docs_generate.py', ['--check']), ('docs_status.py', [])):
        try:
            out = subprocess.run([sys.executable, str(ROOT / 'scripts' / script), *args], cwd=ROOT, capture_output=True,
                                 text=True, timeout=300).stdout.strip()
            print(f'release check (information): {out}' if out else '')
        except Exception as exc:   # never fatal
            print(f'release check (information): {script} did not run: {exc}')


if __name__ == '__main__':
    sys.exit(main())
