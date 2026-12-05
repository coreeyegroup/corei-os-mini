# Changelog

One entry per release, newest first. Heading: `## [x.y.z] · YYYY-MM-DD · Agent: <name>`. Each entry is the hand-over
note for the next agent or person: what changed, gap IDs, decision (DEC) and work item (MW), what was not verified,
and what is next. Rules: `AGENTS.md`. Releases before 1.0.0 are recorded in `docs/DECISIONS.md`.

## [1.7.1] · 2026-12-05 · Agent: Codex
- Save a new strategy and its first draft in one registry transaction from the Library or an approved Studio graph. A rejected draft leaves no empty strategy. Studio opens the exact saved draft in the lifecycle workbench. The Library can open that workbench or carry the preview feed into Backtest.
- DEC-151, MW-45. Production sample-feed and broker execution qualification are outside this fix.

## [1.7.0] · 2026-12-05 · Agent: Claude
- Several agents can work on the repository safely. `AGENTS.md` is the shared rulebook, and `CLAUDE.md` points to it.
  This changelog is backfilled from 1.0.0. `scripts/release_check.py` runs in CI on every pull request and checks:
  - one version in every version file, and a version above the base branch;
  - a changelog entry naming the agent;
  - unique migration numbers, with new ones above main's;
  - unique DEC and MW IDs.

  Releases are tagged `v<version>` automatically on merge. The PR template asks for the agent, the version and
  "merged the latest main".
- Release sign-offs are read from the evidence register. Provider qualification and operations qualification on the
  LIVE checklist are VERIFIED by a current Review record for `SIGNOFF-SANDBOX` / `SIGNOFF-OPERATIONS`; an expired one
  shows EXPIRED. Gap IDs in the register may now be longer, for example `SIGNOFF-OPERATIONS`.
- Built as 1.6.0 and renumbered to 1.7.0 before merge, because PR #75 merged 1.6.0 first — the rule in AGENTS.md
  working as intended.
- DEC-150, MW-44. Not verified: the tag workflow's first run happens on this merge (earlier releases are not tagged).

## [1.6.0] · 2026-12-05 · Agent: not recorded (committed as Core Eye Group; PR #75)
- Strategy Intelligence lifecycle workbench: top-level Studio access restored. A shareable strategy and version
  selection is linked to exact backtests, research campaigns, evidence review, Paper proposal and deployment runtime.
  Adds a read-only campaign history and a minimum-order preflight, using the worker's bar policy and validation
  (eight input groups per request). No DEC or MW was recorded.

## [1.5.0] · 2026-12-05 · Agent: Claude
- C-24: trading accounts per user, enforced by the order engine (place, amend, cancel, release, resolve). Evidence
  register: insert-only, withdrawal, expiry, summary per gap. C-02 confirmed built. Migration 074. DEC-149, MW-43.

## [1.4.2] · 2026-12-05 · Agent: not recorded (committed as Core Eye Group; PR #74)
- Strategy navigation consolidated: the registry and deployment forms sit under Strategies, with the registry as the
  default view. Historical Setup links are routed there with their record context, and the duplicated Dashboard and
  Library strips are removed. No DEC or MW was recorded.

## [1.4.1] · 2026-12-05 · Agent: not recorded (committed as Core Eye Group; PR #71)
- Strategy context is kept from research through to a Paper proposal. Campaign rules can be selected one by one,
  with a read-only scope preflight. Built as "1.4.0" on its branch and renumbered at merge, because 1.4.0 was already
  on main. No DEC or MW was recorded.

## [1.4.0] · 2026-12-04 · Agent: Claude
- C-05/PS-4: REPLACE_PENDING for amendments. C-25: owner-defined trading day for daily loss. R6: second approver for
  loosening a LIVE limit. PR template. opentelemetry-api capped below 1.46. Migration 073. DEC-148, MW-42.

## [1.3.0] · 2026-12-04 · Agent: Claude
- One expiry dropdown per index in the Options cockpit (weekly and monthly apart). Daily contract download covers
  every Options-desk index. DEC-147, MW-41.

## [1.2.0] · 2026-12-04 · Agent: Claude
- Expiry chosen from the exchange's fixed dates; Processing steps 7–9 aligned in their cards; exits close only the
  basket's own quantity. Migration 072. DEC-146, MW-40.

## [1.1.0] · 2026-12-04 · Agent: Claude
- Trading-time volatility, monthly-only expiries, events, enforced exits, models, history import. Migration 071.
  DEC-145, MW-39.

## [1.0.0] · 2026-12-04 · Agent: Claude
- Options intelligence (features, regime, forecast, EV after Indian costs, learning record) and the Options cockpit.
  Migration 070. DEC-144, MW-38.
