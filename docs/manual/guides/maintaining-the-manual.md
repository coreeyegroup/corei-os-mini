---
id: maintaining-the-manual
title: Maintaining the manual
group: Guides
audience: platform
order: 22
code: [backend/src/corei_os_mini/manual.py, ui/src/Manual.tsx, ui/src/ManualText.tsx, scripts/docs_generate.py, scripts/docs_status.py]
updated: 1.45.0
summary: How the manual is written, who sees which part, and how it stays current without ever blocking a release.
---
# Maintaining the manual

> The manual lives in the repository (`docs/manual/`), changes in the same pull request as the code, and is shown in the
> app for each person's role. Nothing about it ever blocks a release: it is kept current by marking, generating and
> a nightly update.

## How it stays current {#current}

```flow
title: Never blocking, always visible
Code changes|any release -> Reference regenerated|scripts/docs_generate.py -> Status recomputed|scripts/docs_status.py -> Review pending|on the page, in Health
Review pending -> Page updated|by the release, or the nightly documentation run -> Up to date
Readers|Report wrong or missing -> Documentation backlog|Manual › Documentation health -> Page updated
```

| Part | Kept current by | Blocks a release? |
|---|---|---|
| Reference (screens, permissions, formulas, settings, jobs, tables) | `python3 scripts/docs_generate.py` rewrites it from the code | No |
| Pages and guides | The release that changes a screen updates its page; anything missed is marked **Review pending** with the changes since | No |
| Freshness | `python3 scripts/docs_status.py` writes `docs/manual/STATUS.json` | No |
| Readers' reports | Manual › Documentation health (close with Done / Decline) | No |

`release_check.py` prints both scripts' results as **information** at the end of every check.

## What "detailed" means {#standard}

[Signals](manual:page-signals) and [Signal cockpit](manual:page-cockpit) are the standard for every screen page. Each section has: what to
use it for, every control or field, what each result or status means, a worked example with real numbers where something is
calculated, and what to do next. Check each statement against the code, and calculate examples with the platform's own functions.

A section under 60 words counts as too short. A page with one or more of them is marked **Needs detail**, never *Up to date*, on the page
and in Documentation health.

## In every release {#release}
1. Update the page of each screen you changed (sections, settings, steps).
2. `python3 scripts/docs_generate.py` — rewrites the reference.
3. `python3 scripts/docs_status.py` — recomputes STATUS.json (pages behind the code are listed).
4. Commit the changed pages, reference and STATUS.json with the release.

## How a page is written {#format}

Every file starts with a header:

```
---
id: page-signals              unique; used in links (manual:page-signals)
title: Signals
group: Pages                  Start · Guides · Pages · Reference
view: Signals                 the left-bar item it explains (the 📖 button opens it)
audience: everyone            everyone · platform · firm · individual (a list is "any of")
permissions: [order.place]    optional: any of these permissions
order: 30
code: [ui/src/TradingViews.tsx, backend/src/corei_os_mini/trading/signals.py]   what it describes (for Review pending)
updated: 1.44.0
summary: one line
---
```

Writing rules: plain words, short sentences, point by point; one idea per line; the exact names of buttons in **bold**;
steps numbered; a table for anything compared; a diagram for any flow. Basic first, advanced last.

| You write | It shows |
|---|---|
| `## Formula proof {#proof}` | A heading; `proof` is the section id, so 📖 jumps here and "On screen now" marks it described |
| A code block marked `flow`, lines like `A\|small text -> B -> C` | A flow diagram, one row per line |
| A code block marked `tree`, indented lines | A structure drawing |
| A code block marked `chart`, lines like `Label \| 0.5 \| note` (`title:` and `unit:` first) | A bar chart; negative values go left |
| A code block marked `levels`, lines like `TP1 \| 1.1010 \| note` | A price ladder |
| `:::note` / `:::tip` / `:::warn` / `:::steps` … `:::` | Coloured call-outs |
| `:::sections` … `:::` | The screen's sections as they are now, each ✓ described or not yet |
| `:::platform` / `:::firm` / `:::individual` / `:::perm risk.limit.edit` … `:::` | A part only those readers receive (filtered on the server) |
| `[text](manual:page-risk#limits)` | A link to another page |
| `[text](app:Risk/limits)` | A link that opens the screen |

:::warn
Never put a password, key, token, account number or server address in the manual. It is read by many people.
:::
