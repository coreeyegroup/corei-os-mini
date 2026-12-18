#!/usr/bin/env python3
"""Generate the reference chapters of the manual from the code, so they can never drift (1.44.0, DEC-208).

Why it exists: the owner asked for a manual that stays true while the platform keeps changing. The parts that are
facts of the code (the sections of every screen, every API route and the permission it needs, every formula, every
default setting, background jobs, database tables) are written by this script, not by hand.
Purpose: write docs/manual/reference/*.md. `--check` only reports which files are out of date (never fails the build).
Responsibilities: read the UI sources, the access route map, the formula registry, the settings defaults, the SQL
migrations; write plain Markdown tables.
Must never: write secrets or values from a database; fail a release (exit code 0 in --check, unless the script itself
breaks); change any other file.
Dependencies: the backend package importable (backend/src on the path). Consumers: the Manual screen, release_check.
Position: tooling.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs' / 'manual' / 'reference'
sys.path.insert(0, str(ROOT / 'backend' / 'src'))

HEAD = ('---\nid: {id}\ntitle: {title}\ngroup: Reference\naudience: {audience}\norder: {order}\ngenerated: true\n---\n'
        '# {title}\n\n> Written by `scripts/docs_generate.py` from the code on every release. Do not edit by hand: change '
        'the code and run the script.\n\n')


def cell(text) -> str:
    return str(text if text is not None else '').replace('|', '\\|').replace('\n', ' ').strip()


# ---------- screens: every left-bar item and its sections, with the hint the screen shows ----------
SECTION = re.compile(r"\{\s*id:\s*'([\w-]+)',\s*label:\s*(['`\"])(.+?)\2,(.{0,400}?)hint:\s*(['`\"])(.+?)\5", re.S)
SHELL = re.compile(r'<StageShell\s+view="([^"]+)"')
FILE_VIEW = {'Configuration.tsx': 'Configuration', 'MarketData.tsx': 'Market data', 'Infrastructure.tsx': 'Infrastructure',
             'StudioFlow.tsx': 'Strategy Studio'}


def screen_sections() -> tuple[dict[str, list[tuple[str, str, str]]], list[str]]:
    found: dict[str, list[tuple[str, str, str]]] = {}
    for f in sorted((ROOT / 'ui' / 'src').glob('*.tsx')):
        text = f.read_text()
        shells = [(m.start(), m.group(1)) for m in SHELL.finditer(text)]
        for m in SECTION.finditer(text):
            view = (next((v for pos, v in shells if pos > m.start()), None) or FILE_VIEW.get(f.name)
                    or (shells[-1][1] if shells and shells[-1][0] < m.start() else None))
            if not view:
                continue
            row = (m.group(1), m.group(3), re.sub(r'\$\{[^}]*\}', '…', m.group(6)))
            if row[0] not in [r[0] for r in found.setdefault(view, [])]:
                found[view].append(row)
    # Access: s('id', 'Label', 'Group', 'hint', …)
    acc = (ROOT / 'ui' / 'src' / 'Access.tsx').read_text()
    for m in re.finditer(r"s\('([\w-]+)',\s*(?:'([^']+)'|[^,]+?\?\s*`[^`]*`\s*:\s*'([^']+)'),\s*'\w+',\s*'((?:[^'\\]|\\.)+)'", acc):
        found.setdefault('Access', []).append((m.group(1), m.group(2) or m.group(3), m.group(4).replace("\\'", "'")))
    # Intelligence: labels from nav.ts INTEL_GROUPS, hints from Intelligence.tsx HINTS
    nav = (ROOT / 'ui' / 'src' / 'nav.ts').read_text()
    labels = dict(re.findall(r"\['([\w-]+)', '([^']+)'\]", nav[nav.find('INTEL_GROUPS'):nav.find('BROKER_VIEWS')]))
    intel = (ROOT / 'ui' / 'src' / 'Intelligence.tsx').read_text()
    block = intel[intel.find('const HINTS'):intel.find('};', intel.find('const HINTS'))]
    for k, h in re.findall(r"^\s*([\w-]+): '((?:[^'\\]|\\.)+)',?$", block, re.M):
        found.setdefault('Intelligence', []).append((k, labels.get(k, k), h.replace("\\'", "'")))
    rail = re.search(r'const RAIL:\(View\|\'-\'\)\[\]=\[(.*?)\];', (ROOT / 'ui' / 'src' / 'App.tsx').read_text()).group(1)
    order = [v for v in re.findall(r"'([^']+)'", rail) if v != '-']
    return found, order


def screens() -> str:
    found, order = screen_sections()
    out = HEAD.format(id='ref-screens', title='Reference · Screens and sections', audience='everyone', order=1)
    out += ('Every item of the left bar, in its order, with the sections inside it and the one-line hint each section '
            'shows behind its ⓘ. Sections built at run time (from your data) are listed on each page of the manual under '
            '"On screen now".\n\n')
    for view in order + sorted(set(found) - set(order)):
        rows = found.get(view, [])
        out += f'## {view}\n\n'
        if not rows:
            out += 'Sections are built at run time; see the page of the manual for this item.\n\n'
            continue
        out += '| Section id | Section | What it is for |\n|---|---|---|\n'
        out += ''.join(f'| `{i}` | {cell(l)} | {cell(h)} |\n' for i, l, h in rows) + '\n'
    return out


# ---------- permissions: every API route and the permission it needs ----------
def permissions() -> str:
    from corei_os_mini.access import catalogue as cat, routes
    out = HEAD.format(id='ref-permissions', title='Reference · Permissions and API routes', audience='platform', order=2)
    out += ('Every permission a role can hold, then every API route with the permission it needs. `AUTH` means "signed '
            'in"; the handler then checks the person itself. Classic roles: the four original roles that can still reach '
            'the route.\n\n## Permissions\n\n| Permission | Meaning |\n|---|---|\n')
    out += ''.join(f'| `{k}` | {cell(v)} |\n' for k, v in sorted(cat.PERMISSIONS.items()))
    out += '\n## API routes\n\n| Method | Route | Permission | Classic roles |\n|---|---|---|---|\n'
    out += ''.join(f"| {r['method']} | `{cell(r['path'])}` | `{cell(r['permission'])}` | {', '.join(r['classic']) or '—'} |\n"
                   for r in sorted(routes.routes_table(), key=lambda r: (r['path'], r['method'])))
    return out


# ---------- formulas ----------
def formulas() -> str:
    from corei_os_mini.trading import strategy_lib
    out = HEAD.format(id='ref-formulas', title='Reference · Formulas (strategy library)', audience='everyone', order=3)
    out += ('Every formula the platform can compute, in catalogue order: what it measures, its default settings and '
            'allowed ranges, the data it needs and whether it can run now.\n\n')
    rows = strategy_lib.catalogue()
    fams: dict[str, list[dict]] = {}
    for e in rows:
        fams.setdefault(e['family'], []).append(e)
    out += f'{len(rows)} formulas in {len(fams)} families.\n\n'
    for fam, items in fams.items():
        out += f'## {fam}\n\n| # | Code | Name | Role | Reads as | Defaults (min–max) | Needs | Status |\n|---|---|---|---|---|---|---|---|\n'
        for e in items:
            defaults = ', '.join(f"{k} {v} ({e['ranges'][k][0]}–{e['ranges'][k][1]})" for k, v in e['defaults'].items()) or '—'
            out += (f"| {e['no']} | `{e['kind']}` | {cell(e['label'])} | {cell(e['role'])} | {cell(e['reading'])} | {cell(defaults)} | "
                    f"{cell(', '.join(e['data']))} | {cell(e['status'])} |\n")
        out += '\n'
    return out


# ---------- settings defaults ----------
def settings() -> str:
    from corei_os_mini.access import security
    from corei_os_mini.intel import engine
    from corei_os_mini.riskintel import settings as risk_settings
    from corei_os_mini.stratintel import settings as strat_settings
    from corei_os_mini.trading import truth
    blocks = [('Organisation security (Access › Settings › Security)', security.DEFAULTS),
              ('Intelligence engine (Intelligence › Settings)', engine.DEFAULTS),
              ('Risk intelligence (Risk › Settings)', risk_settings.DEFAULTS),
              ('Strategy intelligence (Strategies › Settings)', strat_settings.DEFAULTS),
              ('Formula proof (Signals › Proof settings)', truth.DEFAULTS)]
    out = HEAD.format(id='ref-settings', title='Reference · Default settings', audience='everyone', order=4)
    out += 'The value each setting has until someone changes it. The page of the manual for each area explains what they do.\n\n'
    for title, d in blocks:
        out += f'## {title}\n\n| Setting | Default |\n|---|---|\n'
        for k, v in d.items():
            out += f'| `{k}` | `{cell(v if not isinstance(v, (dict, list)) or len(str(v)) < 120 else str(v)[:117] + "…")}` |\n'
        out += '\n'
    env = sorted(set(re.findall(r"os\.(?:getenv|environ\.get)\('((?:COREI)_[A-Z0-9_]+)'", '\n'.join(
        p.read_text() for p in (ROOT / 'backend' / 'src').rglob('*.py')))))
    out += ('## Server switches (/etc/corei-os-mini/workstation.env)\n\nRead by the server at start. Values are never shown '
            'here; the operations runbook explains the ones you change.\n\n')
    out += ''.join(f'- `{e}`\n' for e in env)
    return out


# ---------- background jobs and tables ----------
def system() -> str:
    out = HEAD.format(id='ref-system', title='Reference · Background jobs and database tables', audience='platform', order=5)
    leases = []
    for p in sorted((ROOT / 'backend' / 'src').rglob('*.py')):
        for m in re.finditer(r"^LEASE\s*=\s*'([^']+)'", p.read_text(), re.M):
            leases.append((m.group(1), str(p.relative_to(ROOT / 'backend' / 'src'))))
    out += ('## Background jobs with a lease\n\nOne process at a time holds each lease (Infrastructure › Health › Background '
            'jobs shows which).\n\n| Lease | Code |\n|---|---|\n')
    out += ''.join(f'| `{n}` | `{f}` |\n' for n, f in leases)
    out += '\n## Database tables\n\nThe migration that creates each table (`backend/sql`).\n\n| Table | Created in |\n|---|---|\n'
    tables = []
    for p in sorted((ROOT / 'backend' / 'sql').glob('*.sql')):
        for t in re.findall(r'CREATE TABLE (?:IF NOT EXISTS )?([a-z_][a-z0-9_]*)', p.read_text(), re.I):
            tables.append((t, p.name))
    seen = set()
    for t, f in tables:
        if t not in seen:
            seen.add(t)
            out += f'| `{t}` | `{f}` |\n'
    return out


# ---------- the design documents kept in docs/ ----------
def documents() -> str:
    out = HEAD.format(id='ref-documents', title='Reference · Design documents', audience='platform', order=6)
    out += ('The detailed design and audit documents kept in `docs/` (in the repository). The manual explains how to operate; '
            'these record why the platform was built this way. Newest decisions: `docs/DECISIONS.md`; work items: '
            '`docs/GAP_REGISTER.md`; every release: `CHANGELOG.md`.\n\n| Document | Title | Lines |\n|---|---|---|\n')
    for p in sorted((ROOT / 'docs').glob('*.md')):
        text = p.read_text(errors='replace')
        title = next((l.lstrip('# ').strip() for l in text.splitlines() if l.startswith('#')), p.stem)
        out += f'| `docs/{p.name}` | {cell(title)} | {len(text.splitlines())} |\n'
    return out


GENERATORS = {'screens.md': screens, 'permissions.md': permissions, 'formulas.md': formulas, 'settings.md': settings, 'system.md': system, 'documents.md': documents}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--check', action='store_true', help='report out-of-date reference files; never fails')
    a = ap.parse_args(argv)
    os.environ.setdefault('COREI_DOCS_GENERATE', '1')
    stale = []
    for name, fn in GENERATORS.items():
        try:
            text = fn()
        except Exception as exc:   # a broken generator is reported, never fatal in --check
            print(f'docs reference: {name} could not be generated: {exc}')
            if not a.check:
                return 1
            continue
        path = OUT / name
        if path.exists() and path.read_text() == text:
            continue
        stale.append(name)
        if not a.check:
            OUT.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
    if a.check:
        print('docs reference: up to date' if not stale else f"docs reference: out of date ({', '.join(stale)}); run python3 scripts/docs_generate.py")
    else:
        print('docs reference: written ' + (', '.join(stale) if stale else 'nothing (already up to date)'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
