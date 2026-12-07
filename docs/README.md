# COREI-OS-MINI documentation map

One page that says which document answers which question, and which are history (1.26.0, simplification P-G). No
document was removed or renamed: older names and links keep working.

## Current authority (read these first)

| Question | Document |
|---|---|
| Rules every agent follows (versions, numbering, tests, guardrails, deployment) | `../AGENTS.md`, `../CLAUDE.md` |
| What was decided and why (DEC-1 …) | `DECISIONS.md` |
| What is open, partial, done; every gap ID (CR-, MW-, MD-, IG- …) | `GAP_REGISTER.md` (the "Current status" table at the top is the summary) |
| What changed in each release | `../CHANGELOG.md` |
| How the platform is built (modules, flow, boundaries) | `ARCHITECTURE.md`, `WORKFLOW.md` |
| Setting up brokers, accounts, instruments, mappings | `CONFIGURATION_GUIDE.md`, `PROVIDER_CAPABILITIES.md` |
| Market data: collection, bars, quality, archive | `MARKET_DATA_FLOW.md`, `MARKET_DASHBOARD.md` |
| MT5 terminal bridge and push | `MT5_TERMINAL_BRIDGE.md`, `MT5_TERMINAL_PUSH.md` |
| Every calculation and its formula; calculation graphs | `CALCULATION_INVENTORY.md`, `CALCULATION_GRAPHS.md` (one catalogue at `GET /api/trading/formulas`, each formula with its graph) |
| Strategy library | `STRATEGY_LIBRARY.md` |
| Integration gateway (CORE-AI, n8n, stream, backtests, webhooks) | `INTEGRATION_GATEWAY.md` |
| Backups, restore, updates | `BACKUP_RESTORE.md`, `UPDATER.md` |
| Words and their one meaning | the workstation: Settings › Glossary (source `ui/src/glossary.ts`) |

## Plans and blueprints (direction, not current state)

`COREI_OS_MINI_END_TO_END_TRADING_PLATFORM_BLUEPRINT_v1.2.md`, `COREI_OS_MINI_BUILDING_PHASE_DOCUMENTS_v1.4.md`,
`COREI_OS_MINI_MASTER_WORK_PROMPT_v1.1.md`, `COREI_OS_MINI_TECHNOLOGY_TOOL_INVENTORY_v1.3.md`,
`COREI_OS_MINI_FINAL_DOCUMENT_INDEX_v1.1.md` (the November 2026 index; this page supersedes it as the map), `plans/`.
Where a plan and `GAP_REGISTER.md` disagree, the register is current.

## History (kept for the record; do not update)

`AUDIT_2026-11-14.md`, `AUDIT_2026-11-19.md`, `SETUP_AUDIT_2026-11-15.md`. Their findings carry IDs that live on in
`GAP_REGISTER.md` with today's status.

## Keeping this map true

A new document is added to one of the three lists in the same commit. A document that stops being current moves to
"History" with a line naming what replaced it.
