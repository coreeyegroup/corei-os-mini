#!/usr/bin/env python3
"""Which pages of the manual are behind the code (1.44.0, DEC-208). Never blocks a build or a release.

Why it exists: the platform changes every day and the manual must follow without stopping anyone. Each manual page
names the code it describes (`code:` in its header). When that code changed after the page did, the page is marked
"review pending" with the changes since, the screen shows it, and Infrastructure › Health counts it.
1.45.0: a page whose sections are too short to work from is "thin" (shown as "Needs detail"), so a page can never count as
up to date just because it is new.
Purpose: write docs/manual/STATUS.json; print a short report. Changes on the current branch and in the working tree
count as "now", so a release that changes code and its page together is current.
Must never: fail (exit code 0 even when git history is missing: pages are then "unknown"); edit a manual page.
Dependencies: git. Consumers: the Manual screen (via /api/manual), Infrastructure › Health, release_check, AGENTS.md.
Position: tooling.
"""
from __future__ import annotations

import fnmatch
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANUAL = ROOT / 'docs' / 'manual'


MIN_WORDS = 60   # a section of a screen page with fewer words only repeats the hint already on the screen


def depth(path: Path) -> tuple[int, int]:
    """(sections, sections under MIN_WORDS) of a screen page's '## Sections' part."""
    m = re.search(r'^## Sections.*?\n(.*?)(?=^## |\Z)', path.read_text(), re.S | re.M)
    parts = re.split(r'^### ', m.group(1), flags=re.M)[1:] if m else []
    return len(parts), sum(len(p.split('\n', 1)[-1].split()) < MIN_WORDS for p in parts)


def git(*args: str) -> str:
    try:
        return subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True, timeout=60).stdout
    except Exception:   # no git: every page "unknown"
        return ''


def header(path: Path) -> dict:
    text = path.read_text()
    if not text.startswith('---\n'):
        return {}
    out = {}
    for line in text[4:text.find('\n---', 4)].splitlines():
        if ':' in line:
            k, v = line.split(':', 1)
            v = v.strip()
            out[k.strip()] = [x.strip() for x in v[1:-1].split(',') if x.strip()] if v.startswith('[') else v
    return out


def pages() -> list[tuple[Path, dict]]:
    return [(p, header(p)) for p in sorted(MANUAL.rglob('*.md')) if header(p).get('id')]


def status() -> dict:
    changed = set(git('diff', '--name-only', 'origin/main...HEAD').split()) | {
        l[3:].split(' -> ')[-1] for l in git('status', '--porcelain', '--untracked-files=all').splitlines() if len(l) > 3}
    now = int(time.time())

    def last(paths: list[str]) -> int | None:
        if any(fnmatch.fnmatch(c, p) or c.startswith(p.rstrip('/') + '/') for c in changed for p in paths):
            return now
        out = git('log', '-1', '--no-merges', '--format=%ct', '--', *[f':(glob){p}' for p in paths]).strip()
        return int(out) if out else None

    result = {}
    for path, h in pages():
        rel = str(path.relative_to(ROOT))
        code = h.get('code') or []
        if isinstance(code, str):
            code = [code]
        if h.get('generated') == 'true':
            result[h['id']] = {'status': 'generated'}
            continue
        if not code:
            result[h['id']] = {'status': 'unmapped'}
            continue
        doc_at, code_at = last([rel]), last(code)
        if doc_at is None or code_at is None:
            result[h['id']] = {'status': 'unknown'}
            continue
        entry = {'status': 'current' if doc_at >= code_at else 'review', 'doc_at': doc_at, 'code_at': code_at}
        if entry['status'] == 'review':
            subjects = git('log', '--no-merges', f'--since={doc_at + 1}', '--format=%s', '--', *[f':(glob){p}' for p in code]).splitlines()
            entry['changes'] = [s for s in subjects if s][:5]
        if h.get('group') == 'Pages':
            entry['sections'], entry['thin'] = depth(path)
            if entry['status'] == 'current' and (entry['thin'] or not entry['sections']):
                entry['status'] = 'thin'
        result[h['id']] = entry
    return result


def main() -> int:
    st = status()
    version = (ROOT / 'VERSION').read_text().strip() if (ROOT / 'VERSION').exists() else ''
    (MANUAL / 'STATUS.json').write_text(json.dumps({'version': version, 'pages': st}, indent=1, sort_keys=True) + '\n')
    review = sorted(k for k, v in st.items() if v['status'] == 'review')
    print(f"docs status: {sum(v['status'] == 'current' for v in st.values())} current, {sum(v['status'] == 'thin' for v in st.values())} need detail, {len(review)} review pending"
          + (f" ({', '.join(review)})" if review else '') + f", {sum(v['status'] == 'generated' for v in st.values())} generated")
    return 0


if __name__ == '__main__':
    sys.exit(main())
