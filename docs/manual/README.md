# COREI manual (source files)

This folder is the platform's manual. It is shown inside the app (left bar › **Manual**, and 📖 in the top bar), filtered
for each person's role on the server (`backend/src/corei_os_mini/manual.py`).

- `start-here.md`, `guides/` — written by people: how the platform works, flows, runbooks.
- `pages/` — one page per left-bar item: at a glance, who sees what, structure, sections, workflows, settings, how it
  works, troubleshooting.
- `reference/` — generated from the code by `python3 scripts/docs_generate.py`. Do not edit by hand.
- `STATUS.json` — which pages are behind the code, from `python3 scripts/docs_status.py`.

How to write and maintain pages, and how the manual stays current without blocking any release: read the page
**Maintaining the manual** (`guides/maintaining-the-manual.md`).
