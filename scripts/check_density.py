#!/usr/bin/env python3
"""Density check (1.36.0, DEC-187): the owner's rule D — readable type and tight spacing — enforced on every stylesheet
and screen, so no agent can drift again.

Why it exists: the rule lived only as a comment in dense.css; later screens used 8–10.5 px text, 12–28 px padding and
card layouts, and nothing failed. This check runs in CI (scripts/tests/test_density.py) and fails on a breach.
Purpose: report every
  - font size below 11 px (px values, and em/rem below 1 not floored with max(11px, …)) in ui/src/*.css;
  - inline font size below 11 in ui/src/*.tsx (fontSize: 10, fontSize={10});
  - padding, padding-top/bottom or gap of 12 px or more outside structural rules (indents, list markers, icon offsets,
    the shell chrome) listed in STRUCT;
  - a field hint drawn as a caption under the field (Field must use the ⓘ / placeholder; rule E).
Must never: change a file (it only reads); pass a breach silently.
Usage: python3 scripts/check_density.py [ui/src]   → exit 1 with one line per breach.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

STRUCT = re.compile(r'(\bul\b|\bol\b|indent|sb-|tree|menu|filter input|route-preview|warnings|blockers|tab button|\[role="tab"\]|pp-out|df-node|'
                    r'dk-confirm|rl-item|help-icon|panel-heading|set-head|overlay|section-body|\.top\b|\.fw\b|\.fw-|footer|\.pw|cfg-modal|ex-dialog|'
                    r'ck-drawer|blocker-panel|oc-check|win-|\.tab\b|nav-section|reasons|timeline|held|unmet|blocked|golive-steps|remote-guide ol|'
                    r'st-reasons|\.guide\b|palette|cfg-topbar|\.top )')
RULE = re.compile(r'([^{}]+)\{([^{}]*)\}')
FONT_PX = re.compile(r'font-size\s*:\s*(\d*\.?\d+)px')
FONT_EM = re.compile(r'font-size\s*:\s*([^;}]*?)(\d*\.?\d+)(em|rem)\b')
BOX = re.compile(r'\b(padding|padding-top|padding-bottom|gap|row-gap|column-gap)\s*:\s*([^;}]+)')


def check(src: Path) -> list[str]:
    out: list[str] = []
    for css in sorted(p for p in src.rglob('*.css') if 'node_modules' not in p.parts):
        text = css.read_text()
        for m in FONT_PX.finditer(text):
            if float(m.group(1)) < 11:
                out.append(f'{css.name}:{text[:m.start()].count(chr(10)) + 1}: font-size {m.group(1)}px is below 11 px')
        for m in FONT_EM.finditer(text):
            if float(m.group(2)) < 1 and 'max(11px' not in m.group(1):
                out.append(f'{css.name}:{text[:m.start()].count(chr(10)) + 1}: font-size {m.group(2)}{m.group(3)} can fall below 11 px (use max(11px, …))')
        for m in RULE.finditer(text):
            selector, body = m.group(1), m.group(2)
            if STRUCT.search(selector):
                continue
            for b in BOX.finditer(body):
                if any(float(v) >= 12 for v in re.findall(r'(\d*\.?\d+)px', b.group(2))):
                    line = text[:m.start() + len(selector) + 1 + b.start()].count('\n') + 1
                    out.append(f'{css.name}:{line}: {b.group(1)} {b.group(2).strip()} on "{selector.strip()[-60:]}" is 12 px or more')
    for tsx in sorted(p for p in src.rglob('*.tsx') if 'node_modules' not in p.parts):
        text = tsx.read_text()
        for m in re.finditer(r'fontSize\s*(?::|=\{)\s*(\d+(?:\.\d+)?)', text):
            if float(m.group(1)) < 11:
                out.append(f'{tsx.name}:{text[:m.start()].count(chr(10)) + 1}: inline font size {m.group(1)} is below 11')
    conf = src / 'Configuration.tsx'
    if conf.exists() and re.search(r"function Field\([^)]*\)[^{]*\{\s*return <label className=\"cfg-field\">.*\{hint && <small>", conf.read_text()):
        out.append('Configuration.tsx: Field draws its hint as a caption under every field (rule E: placeholder and ⓘ)')
    return out


def main() -> int:
    src = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / 'ui' / 'src')
    breaches = check(src)
    for b in breaches:
        print(b)
    print(f'density check: {"OK" if not breaches else f"{len(breaches)} breach(es)"}')
    return 1 if breaches else 0


if __name__ == '__main__':
    sys.exit(main())
