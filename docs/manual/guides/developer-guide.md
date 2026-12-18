---
id: developer-guide
title: Developer guide
group: Guides
audience: platform
order: 21
code: [AGENTS.md, scripts/release_check.py, scripts/check_density.py, .github/workflows/broker-accounts.yml]
updated: 1.44.0
summary: How the code is organised, how a change is made, tested and released — for people and agents.
---
# Developer guide

> `AGENTS.md` is the rulebook for every person and agent changing this repository. This page explains it in order.

## Repository layout {#layout}

```tree
backend/
  src/corei_os_mini/   the API and every rule (one module per area; headers say what each must never do)
  sql/                  numbered migrations (NNN_name.sql), applied in order on deploy
  tests/                pytest suites (a real PostgreSQL)
ui/
  src/                  the screens (React + TypeScript), one file per area
  tests/                jsdom tests (*.cjs) with mocked API
docs/
  manual/               this manual (pages, guides, reference generated from the code, STATUS.json)
  DECISIONS.md          every decision (DEC-n)
  GAP_REGISTER.md       every work item (MW-n)
scripts/                deploy, release checks, documentation generators
CHANGELOG.md            one entry per release: the hand-over note
```

## How a change is made {#change}

```flow
title: From request to server
Request -> Branch|from the latest origin/main -> Code + tests -> Manual pages|update what changed -> Records|VERSION, CHANGELOG, DEC, MW
Release check -> Pull request -> CI|twice, green -> Merge -> Server update|runbook
```

:::steps
1. Start from the latest `origin/main`; merge it again before taking a version number (other agents change it too).
2. Make the change with its tests (backend `pytest`, UI `npm test`). A feature is not done on a mock or a compile alone.
3. **Update the manual pages** of the screens you changed (see [Maintaining the manual](manual:maintaining-the-manual)).
4. Bump the version in `VERSION`, `backend/pyproject.toml`, `ui/package.json` and the first lines of `ui/package-lock.json`.
5. Write the CHANGELOG entry (`## [x.y.z] · date · Agent: name`), the decision (DEC-n) and the work item (MW-n).
6. Run `python3 scripts/release_check.py --base origin/main` and `python3 scripts/check_density.py`.
7. Push, open the pull request, wait for both CI runs to be green, merge. Never merge over a red check.
8. Give the server update commands ([Operations runbook](manual:operations-runbook#update)).
:::

## Rules that are checked {#checked}

| Rule | Checked by | Fails the build? |
|---|---|---|
| Versions agree; CHANGELOG entry names the agent | `release_check.py` | Yes |
| DEC and MW numbers unique | `release_check.py` | Yes |
| Every backend file's header says what it must never do | `release_check.py` | Yes |
| Readable type, tight spacing | `check_density.py` | Yes |
| Every API endpoint has a permission decision | backend tests | Yes |
| Manual reference current, pages behind the code | `docs_generate.py --check`, `docs_status.py` | **No — information only** |

## Safety rules for code {#safety}
- No floating point for money, price, quantity, P&L or risk; Decimal / NUMERIC.
- Trading decisions use market time, never the machine clock.
- An order with an unknown outcome is never resent.
- Every protected change writes its audit row in the same transaction.
- Live trading off by default; nothing enables it without the owner.
- No secrets in code, tests, fixtures, logs or this manual.
- No Kubernetes, Docker, Kafka or Redis: one bounded application.
