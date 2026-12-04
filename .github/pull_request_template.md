## Agent and version
- Agent (Claude, Codex, ChatGPT, person):
- Version (next above main's VERSION):
- [ ] Merged the latest `origin/main` just before opening this; numbers (version, DEC, MW, migration) taken after that
- [ ] `CHANGELOG.md` entry `## [x.y.z] · date · Agent: <name>`
- [ ] `python scripts/release_check.py --base origin/main` prints OK

## Gap and decision
- Gap register IDs closed or changed (docs/GAP_REGISTER.md, e.g. C-05, MW-42):
- Decision record (docs/DECISIONS.md, DEC-…):
- Track: core-lifecycle / market-specific (which market):

## What changed
-

## Evidence (claims are backed by tests)
- Tests added or changed (rejects, timeouts, partial fills, disconnects, stale data, restarts, breaks — as they apply):
- Backend and UI test results:
- Screens checked:

## Guardrails
- [ ] No Kubernetes, Docker, Kafka or Redis
- [ ] No float for price, quantity or money
- [ ] Market event time in trading logic
- [ ] No path resends an order whose outcome is UNKNOWN
- [ ] Risk rejections and kill switches cannot be bypassed
- [ ] LIVE stays off by default; no live configuration changed
- [ ] State change and audit in the same transaction
- [ ] No secrets in code, fixtures or logs
- [ ] Header docstring in every new file
- [ ] Money, order or risk change reviewed by a second reviewer

## Verified / not verified
- Verified:
- Not verified:
