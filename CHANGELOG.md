# Changelog

One entry per release, newest first. Heading: `## [x.y.z] · YYYY-MM-DD · Agent: <name>`. Each entry is the hand-over
note for the next agent or person: what changed, gap IDs, decision (DEC) and work item (MW), what was not verified,
and what is next. Rules: `AGENTS.md`. Releases before 1.0.0 are recorded in `docs/DECISIONS.md`.

## [1.50.1] · 2027-01-01 · Agent: Claude
Fix release for two build and test tools (owner, 1 Jan 2027: "yes proceed check build / modify and merge", after the
server update printed "2 vulnerabilities (1 high, 1 critical)"). MW-112, no migration, no screen or server code
changed. Live stays off.
- **vite 8.3.6 → 8.4.6** (the tool that builds the screens; `ui/package.json` now asks for 8.3.7 or newer). Advisory
  GHSA-p4f5-76q4-ffq7: a development server that is reachable from the network permits remote code execution, in
  vite 8.3.0 to 8.3.6. The deployment only runs `vite build`; the development server (`npm run dev`) is not started by
  any script or service of this project, so the running site was not exposed through it (read from the deploy
  scripts; not tested on the server).
- **parse5 8.1.0 → 8.1.1** (used by jsdom in the screen tests only). Advisory GHSA-wp8c-jm64-5g84: denial of service
  through malformed input. It is not part of what the site serves.
- `npm audit` in `ui/` now reports 0 vulnerabilities. Seven further packages moved with vite inside their allowed
  ranges (lock file only).
- Tests: the screens build with the new tool and all eight UI suites pass (152 PASS lines). No test was added: nothing
  the platform does changed.
- Not verified: the advisories' full text beyond their titles and version ranges; the server after the update.
- Proposal, not built: an `npm audit` step in CI. It would also stop unrelated releases whenever a new advisory
  appears, so it needs the owner's decision.

## [1.50.0] · 2027-01-01 · Agent: Claude
Completing what Parts 1 and 3 left open (owner, 1 Jan 2027: "continue / complete the partial build"). Audit L-01
(Part 1, optional slice) and AC-03 (Part 3, continued). MW-111, DEC-215, no migration. Live stays off; no plan was
resumed, no order placed and nothing on the server touched by this release.
- **Plans paused by the disk guard can be resumed together, by a person (L-01)** (`md/plans.py`,
  `GET /api/md/plans/disk-paused`, `POST /api/md/plans/disk-paused/resume`): the preview lists exactly the plans the
  guard paused and nobody has touched since, with how full the disk is now and the pause level. Resume is refused
  while the disk is at or above the pause level (the guard would pause them again at once). Below it, one step with a
  reason resumes the listed plans or a chosen subset; one audit row per plan (`MD_DISK_RESUME`) and one `DISK` event.
  A plan a person paused, changed or archived stays as it is. Nothing resumes by itself; strategy runs, cockpit
  watches and orders are not involved. Market data › Collection plans shows the line **Paused by the disk guard**
  with **Check again** and **Resume all N →**.
- **More controls ask the server's own check (AC-03, continued)**: 41 controls now use `ctx.may` with their exact
  route (11 before): Signal cockpit (promote a formula, add to the library, research, watch), Execution (run the
  algos, dispatch, look up, release), Risk (states, playbooks, risk actions, profile, budgets, cases, reports,
  scenarios), Portfolio and Post-trade (partitions, copy links, broker read, reconcile), Strategies (evaluate gates,
  move, waive, candidate, stage of an intelligence), Calculation graphs (approve, retire, stop a binding). The broad
  role flag stays the fallback for an older server. A new fixture fails when a control names a route the application
  does not declare, so a renamed route cannot silently hand the decision back to the role flag.
- Not converted: about 96 controls on research tools, settings forms, Strategy Studio steps and the option chain
  still follow the broad roles. They need each role signed in to be qualified and stay in Part 7.
- Tests: `backend/tests/test_disk_pause_recovery.py` (2 fixtures, 8 cases), `backend/tests/test_exact_permissions.py`
  (2), the disk-pause case in `ui/tests/marketdata.cjs`.
- Docs: manual pages market-data (Resume plans after a disk pause), cockpit, execution, risk, portfolio, post-trade,
  strategies and flow (which controls follow the exact check); guides roles (the full list), operations-runbook (two rows: research symbols stopped collecting; the web server losing port 443 after a
  restart, as seen on 31 Dec 2026).
- Not verified: the live server (its disk was 94 % full on 31 Dec, above the 92 % pause level, so a resume there is
  refused until space is freed); each non-classic role signed in; a second human reviewer.

## [1.49.0] · 2027-01-01 · Agent: Claude
Part 3C · Strategy readiness and promotion evidence (owner, 1 Jan 2027: "ok proceed to build next part … build /
test - merge - push - give commands to update"). Audit IDs ADD-01, ADD-02, N7, D3, D8, D9, D10, T2, T3, T4, T6, T9 and
the readiness part of T12 from the reconciled 1.45.0 flow audit. MW-110, DEC-214, migration 125 (additive). Live stays
off; no order, approval, activation or stage move was made. Case steps, version approval, deployment activation and
order sending keep their own checks; Paper still needs no gate.
- **Every gate judges one exact candidate version (ADD-01, ADD-02)** (`stratintel/evidence.py`, `stratintel/gates.py`):
  the research gates (G0–G3) the latest version that is not retired, the promotion gates (G4–G6) the latest approved
  version, or the version a person names on the case. G2 reads that version's own backtest, G3 its own robustness run,
  G5 its own Pilot run, G6 its own approval. A record of another version does not count, and the failing check says
  whose record exists. Before: the latest or earliest record of any version.
- **G4 measures the Paper record** of the candidate's own Paper run: active days (a day with an evaluated closed bar;
  paused days and calendar days do not count), closed trades, the result after costs from the one portfolio formula
  (realised − commission + broker charges + swap), edge decay and operational health with the time they were measured,
  and a backtest of the same version on the run's instrument and timeframe. A figure that was never measured reads
  "not measured" and does not pass where the mode requires it. Before: calendar days since the earliest Paper
  activation, passing with decay and health never measured.
- **Two Paper runs are never picked from silently**: the only activated Paper run of the version is the record;
  with several, the gate asks a person to name one. `POST /api/strategy-intel/cases/{id}/candidate` names the
  candidate version and its Paper record with a reason (audited; case history kind CANDIDATE) or returns both to the
  rule. Only a Paper run of that very version is accepted.
- **Active days are a ledger** (`si_active_days`): the strategy runtime adds the day when it evaluates a newly closed
  bar of a running deployment. Days before this release come from recorded runtime signals and can only be too few.
- **A stored gate result says what it judged** (`si_gate_results.candidate_version_id`, `evidence`): the version and
  its logic fingerprint, the records read, the thresholds and the policy. Results stored earlier stay as they are and
  read "candidate not recorded".
- **Five gate states instead of pass / not yet (T2)**: never evaluated, passed, failed, expired (stored for another
  version or logic, or older than the re-validation period) and waived (who, until when, why). A waiver recorded from
  this release belongs to the version it was given for; an older waiver keeps its scope.
- **One readiness answer (N7, T4, D3, D9, T3)** (`stratintel/readiness.py`, `GET /api/strategy-intel/readiness`):
  state, label, next step, reasons, candidate, Paper record, gate states, what differs. Labels: Version approved ·
  Paper proposed / active / paused with Paper evidence incomplete, Review paper results or Ready for Pilot · Pilot ·
  Live · Retired, and the case stage before a version is approved. The Strategy book, Strategies & evidence, Strategy
  Studio and the desk pipeline show it word for word. A paused, losing Paper run reads "Paper paused · Review paper
  results"; it no longer reads "Promote to pilot".
- **Health beside performance, with dates (D8, T3)**: operational health is labelled as such (no profit input) and
  shown with when it was measured, next to the result after costs and what it is counted over (closed trades, fills,
  evaluated signals).
- **"Records differ" names the difference (T9)**; **an approval with no stored evidence snapshot says so (T6)**, with
  its date and approver; nothing is inferred.
- **The two Retail / Professional / Institutional policies show their own name and value (D10)** on both screens:
  Strategy gates (stage moves) and Strategy evidence profile (version approval). They are not tied together.
- **One line about what is running (T12, readiness part)** on Strategy book, Dashboard and Runtime, from the run
  records. The worker's own heartbeat stays in Part 4.
- New thresholds per mode in Strategy intelligence settings: `paper_trades` (5 · 10 · 30) and `paper_require_decay`
  (off · on · on). `paper_days` and `pilot_days` now count active days. All remain editable.
- Behaviour that changes for an operator: a move to Pilot that passed on calendar age alone is now refused until the
  Paper record is measured (or waived where the mode allows); a move to Live reads the Pilot run and the approval of
  the candidate version. Nothing that was already moved is moved back.
- Tests: `backend/tests/test_strategy_readiness.py` (7 fixtures; they cannot run on 1.48.0, where the G4 fixture's
  first case passes the gate), desk answer in `test_workspace_control.py`, `ui/tests/strategies.cjs` (5 screens).
- Docs: manual pages strategies (Strategy book, Strategies & evidence, Dashboard, Runtime, settings, three workflows,
  How it works), studio (Go live), workspaces (desk pipeline), risk (two policies).
- Not verified: a real broker; the live server and screens (the owner runs the update); a second human reviewer; the
  real strategies' readiness after the update (EMA_EURUSD_M5 is expected to read "Paper paused · …").

## [1.48.0] · 2026-12-30 · Agent: Claude
Part 3 · Protection, order evidence and access (owner, 29 Dec 2026: "proceed to part 3 build/test - merge - push …
build everything from part 3 in detail"). Audit IDs EX-02, EX-04, EX-05, EX-06, AC-01, AC-03 and the route checks of
D11 from the reconciled 1.45.0 flow audit. MW-109, DEC-213, migration 124 (additive). Live stays off; no real order
was placed, approved, amended or resolved.
- **Entries of a position are tracked as legs (EX-04)** (`trading/legs.py`, `oms_protection_legs`,
  `oms_protection_leg_fills`): one per order that opens or adds while a stop or target is in play, with what is left
  of it, its own levels and every fill that opened or reduced it (reason: take-profit, stop-loss, the broker, a
  close; linked or oldest-first). The paper protective worker closes leg by leg, each at its own level and quantity,
  the stop first when one price meets both, never more than the position holds. Positions without legs close whole,
  as before. Broker exits name the entry they closed. Portfolio › Positions › Entries shows them.
- **The stop after TP1 follows fills, once (EX-02)** (`trading/protection.py`, `cockpit_protection_steps`): a bar at
  TP1 is an observation; when exit fills have closed the first entry by take-profit, the stop of each open entry goes
  to the entry price or entry plus costs (`tp1_stop_basis`). Where COREI holds the stop it is written; a working
  broker order is amended through `oms.modify`; otherwise the step is a visible manual task. States: APPLIED,
  MANUAL_REQUIRED, REJECTED, UNKNOWN (never asked twice; read again after the look-up), MANUAL_DONE, LEFT_AS_IS,
  NOT_NEEDED. A person with the right to the account confirms or leaves a step, with the stop seen at the broker.
  `tp1_stop` = `ALERT` keeps the old alert-only behaviour. The old alert remains only for plans without legs.
- **One word per order at every entry (EX-05)** (`oms.outcome`, `oms.outcomes`): refused, held, accepted, sent, partly
  filled, filled, unknown, ended. Cockpit Approve and Auto answer per order and in one line; an all-refused batch is
  an error, never "placed". Decision queue: a refused decision keeps its window open with the reasons; Execute all
  counts by outcome.
- **Closing an uncertain order by hand needs evidence (EX-06)** (`oms.resolve`, `oms.resolve_replace`, Studio leg):
  where it was seen and what was seen, a deal number for a fill, or the stated reason none could be obtained.
  Kept append-only in `oms_order_resolutions` with COREI's own last look-up. **A late fill is booked on the same
  order** (`oms.late_fill`, `posttrade.book_late_fills`): once, never a new order or a resend; the earlier conclusion
  stays, the correction is added, a critical alert is raised.
- **Named-account grants narrow every read and write (AC-01)**: a RESTRICTIVE row rule `corei_account` beside the
  organisation rule on every table with an account (51 tables), fed per request from the member's active grants
  (`access.context.session_scope`). Platform roles, classic roles in the first organisation and organisation-wide
  grants are not narrowed. The order engine lifts the limit for its own work after `require_trading_account`
  (`context.engine`), so risk limits still add up the organisation. Organisations in their own schema get the rule too.
- **Buttons follow the server's own check (AC-03)**: `POST /api/access/may` answers for a list of actions with the
  same `routes.check` the request goes through; Signal cockpit, Decision queue and the order window use it
  (`ctx.may`). New rule: confirming a protection step needs `trading.order.place`.
- **D11 route checks**: fixtures read the source: only the order engine writes an order, the ten callers of
  `oms.place` are named, `place` runs the risk check before approval, the send path reads it again, and every manual
  resolution goes through the evidence rule.
- Fixtures: `test_protection.py` (9 and 4 sub-cases), `test_order_evidence.py` (10), `test_account_scope.py` (4, under
  row-level security as a non-superuser); screen tests for the evidence fields and the refused decision.
- Docs: `docs/manual/pages/cockpit.md` (Protection after TP1, history, approve message), `execution.md` (Decision
  queue, Unknown, steps), `portfolio.md` (Entries), `access.md` (named accounts, buttons).
- Changed on purpose: a manual resolution without evidence is refused (422); callers of the API must send it.
- Limit: a late fill is recognised from the broker's deal list (the MT5 book). On other venues it still shows as a
  reconciliation break, as before.
- Not verified: a real broker (all broker cases use scripted answers); the server (the owner runs the update); a
  second human reviewer; MT5's own stop change for a filled position (the bridge has no such action yet, so MT5 gets
  the manual step).
- Not built, proposals: an MT5 bridge action to change a filled position's stop (the platform has one), which would
  turn MT5's manual step into "moved"; exact per-button permissions on the remaining screens (Part 7).
- Next: Part 3C · Strategy readiness and promotion evidence (not approved).

## [1.47.1] · 2026-12-29 · Agent: Claude
Fix after the outage of 28 Dec 2026 (owner, 29 Dec: "check the result of step 5, fix the necessary"). MW-108, DEC-212,
migration 123 (additive). Not part of the 8-part plan. Live stays off; no order path is touched.
- **What happened.** 1.40.7 added the market-data event `CLOCK_UNSURE` without adding it to the database's list of
  event kinds. It is written when a broker clock is measured from old prices, which first happened at the market
  opening of 27 Dec 22:01 UTC after the Christmas closure. The database refused the event; the collector saves a
  second's prices, bars, quality, events and status as one write, kept everything, and tried again every second with a
  growing backlog: 12,641 tries, nothing saved, about 22 GB in the recovery archive in 3.5 hours, a full disk, the
  database stopped 02:30–03:32 UTC on 28 Dec. At the full disk an error inside the error path ended the writer thread:
  the collector stayed "active" and saved nothing until its next restart.
- **`CLOCK_UNSURE` is an allowed kind** (migration 123). A fixture reads the database's list and every kind in the
  code and fails on any difference. Market data › Events: the Kind filter lists it, and four kinds it lacked
  (`FEED_FROZEN`, `FEED_DISPUTE`, `GAP_SCAN`, `LEASE`).
- **One refused event never undoes the prices beside it** (`md/store.save_event`): each queued event has its own
  savepoint; a refused one is recorded as an `ERROR` event with the refused kind, details and reason.
- **A refused write is never tried again as it is** (`Collector._write_failed`): it is saved part by part and row by
  row; refused rows go to `<market-data folder>/rejected/<date>-<part>.jsonl` (prices are not copied: the journal has
  them), are counted and reported as one Critical `ERROR` event per part every five minutes.
- **An unreachable database is retried after 2, 4, 8 … 60 seconds**, one log line a minute; journals are still synced
  every second. Waiting quality rows (50,000) and events (5,000) are bounded like prices (500,000); what is dropped
  is counted in the next `BACKLOG` event.
- **Nothing can end the writer thread**, and a failed journal write no longer raises when the database is down too.
- Fixtures: `backend/tests/test_collector_write_safety.py` (8; all failed on 1.47.0).
- Test fixture corrected (no product change): `test_options_intel_v11` kept a contract expiring on 29 Dec 2026 while
  resolving "this month's expiry" for the day the suite runs; on that day, after 18:30 UTC, the server's Indian date and
  the runner's UTC date picked different contracts and the check failed. The fixed-date rows are now removed once
  their own assertions are done.
- Docs: `docs/manual/pages/market-data.md` (Events), `docs/manual/guides/operations-runbook.md` (When something breaks).
- Not verified: on the server (the owner runs the update); a real broker feed. The 22 GB the burst left in the archive
  folder is not removed by this release: no code deletes archive files, and that needs the owner's separate approval.
- Not changed: the collector's one write per second, the journal, the backlog limit for prices, every event kind.
- Next: Part 3 · Protection, order evidence and access (approved 29 Dec).

## [1.47.0] · 2026-12-26 · Agent: Claude
Part 2 · Decision safety and dispatch (owner, 26 Dec 2026: "lets proceed to part 2"). Audit IDs SG-01, SG-02, SG-03,
RK-01, EX-01, EX-07, EX-09 and the common part of D11 from the reconciled 1.45.0 flow audit. MW-107, DEC-211,
migration 122 (additive). Live stays off; no real order was placed, approved or changed.
- **One check before any cockpit plan is placed** (`cockpit.admit`), for a person's approval and for Auto alike, with the
  watch and the plan locked: validity, bar age (`max_bar_age`, default 2 bars), the watch unchanged and active, the
  account and book, and the shared pre-trade checks. A refusal names its reason, is kept in the plan's history, and
  creates no order. Expired and old-bar plans become Expired; a Shown plan now expires like a Pending one (SG-01).
- **A plan stores what it was made for**: watch revision, source account and symbol, timeframe, instrument, the account
  and the paper or broker book, risk % and pick. Saving a watch with one of these changed supersedes its open plans in
  the same transaction, with the person and the reason (new state Superseded). A paused watch places nothing (SG-02).
- **"Decide now" and "Run the loop now" evaluate only.** They never place an order, whatever the watch mode and the
  runtime state; the answer says why nothing was placed. Two fast clicks give one decision (SG-03).
- **Size from the exact book.** Equity and open positions of the paper or the broker book of the account, never the
  whole account; the size line names the book and the valuation time; a book with a holding that cannot be valued gives
  no size and says why. The cockpit view has a Book choice (RK-01).
- **Recheck before a real order is sent** (`execution.recheck`, risk phase DISPATCH), under the order lock: every risk
  limit against the book now (without the order's own reservation), kill switches and states, the placer's permission,
  the deployment, price and market hours, and the order's lifetime. A lowered limit, a revoked grant or an ended
  lifetime rejects the order and nothing is sent; an order that only reduces a position still passes (EX-01).
- **Order lifetime is its own field.** `oms.place(good_till=…)`; a cockpit order ends with its plan unless
  `order_lifetime` is GTC. Paper: expired. Broker: not sent after its end; a working one is cancelled at the broker
  through the normal cancel path and confirmed there (EX-07).
- **Plan history** (`cockpit_decision_events`, append-only; Decisions › History): generated, attempted, refused, placed,
  partial, failed, rejected, expired, superseded, TP1, stop — with actor, reason and order links (EX-09). A plan with
  one refused leg is recorded as Partial with both orders linked; legs are placed all-or-none when one raises.
- **Shared pre-trade checks** (`trading/checks.py`): price age, spread, market hours and event window are one function
  used by strategy signals and cockpit plans; reasons and wording unchanged for signals (D11, common part).
- **Completeness pass before merge (owner: "make sure nothing is missing in part 2"):** permission is part of the one
  check (the approver, or the person an Auto watch acts for; a refusal is on the plan's record and the plan stays open
  for a permitted person); the size respects the room left under a position limit **in that book** and says how old the
  book's valuation prices are (`valuation_max_age_min` 60, `valuation_stale` WARN or REFUSE); the plan's history also
  records what became of its orders (`order refused` at sending, `order ended` with the lifetime); Orders and Waiting
  show an order's end time. Further fixtures: restart (a bar is decided and placed once), an old screen (stale watch
  revision, second click), reduce-only at sending, and the recheck on the Upstox, Binance, Bybit, IBKR and FIX routes.
- Settings: Cockpit › Settings › Plan gains `max_bar_age`, `order_lifetime`, `valuation_max_age_min` and
  `valuation_stale`; an out-of-range research setting now answers 422 with the field instead of a server error.
- Changed behaviour to know: a manual click no longer places on an Auto watch (approve the held plan); open plans made
  before this release take their identity from their watch once, at the update (recorded in their history); two risk
  pacing limits (orders per minute, seconds between trades) are not repeated at sending.
- Docs: cockpit, execution, risk, trading-flow; reference regenerated.
- Not verified: the live site after deploy; a real broker (every dispatch fixture uses a scripted venue on DEMO: MT5,
  Upstox, Binance, Bybit, IBKR, FIX).
  Next: the owner's update; Part 3 on approval.

## [1.46.0] · 2026-12-26 · Agent: Claude
Part 1 · Recovery and disk (owner, 25 Dec 2026: "ok proceed to part 1"). Audit IDs OPS-01, OPS-02, OPS-03, L-06 from the
reconciled 1.45.0 flow audit. On 20 Dec 2026 the disk filled (WAL archive 61 GB, never compressed or expired, one base
backup), PostgreSQL stopped, and no alert arrived. MW-106, DEC-210, migration 121 (additive).
- **Archive writer and reader** (`scripts/corei_recovery.py`, standard library only): each archive file is written under a
  temporary name, compressed, read back and compared, flushed, and only then named; a repeat succeeds, a different file
  under a stored name is refused and both are kept; another cluster or too little room is refused. The reader returns
  plain and compressed files (the archive holds both since the outage) and stops a restore on a damaged, cut or
  conflicting file.
- **Base backups** are taken into `<time>.incoming`, checked file by file against their own list, then published with a
  record; a failed one is `<time>.failed` and never counts. The daily job takes one only after the owner allows it
  (`recovery-setup.sh base-schedule on`).
- **Expiry plan — a report only.** Keep, could expire, held, each with the reason and size. Blocked by: fewer verified
  backups than agreed, a gap, a damaged, conflicting or unclassified file, another cluster, a missing timeline history.
  **No code in this release removes an archive file or a base backup.**
- **Restore-to-a-time drill** on a scratch cluster (own folder and socket, no network port, archiving off, no COREI
  service): proves the moment reached, records the time taken and row counts, removes the scratch folder. The latest
  attempt and the last good drill are kept apart.
- **Health** no longer calls point-in-time recovery OK from the archiver counter. Separate rows: WAL archiving, Recovery
  checks, Base backups, Point-in-time recovery (the window a restore can reach now), WAL archive folder (size, growth,
  days until full), Restore-to-a-time drill, Expiry plan; each volume once with bytes **and inodes**; the older drill
  is labelled "Dump restore".
- **Nightly steps** each store their result (`ops_job_runs`); a step that raised **or returned an error** is FAILED, the
  later steps still run, and the run exits non-zero. "Not set up" is not a failure. One nightly run at a time.
- **Alerts once.** Open problems (disk at 80 % / 90 %, archiving failing, no verified base backup, gap or damaged file,
  late backup, failed nightly step, silent host check) are kept in `ops_conditions`: told when they start, at once when
  they get worse, again after `ops_alert_repeat_hours`, and "Recovered" when over. A 5-minute host check also pings an
  optional outside address, so an alarm works while PostgreSQL is down.
- **Catch-up backup** (L-06): when the last good database backup is older than `md_backup_late_hours` (26), one is tried
  by itself. One backup at a time across the nightly job, "Run backup now" and the catch-up (PostgreSQL session lock);
  deferred with a reason when the backup volume lacks room (`md_backup_min_free_gb`); a failed try waits 6 hours.
- **Owner's set-up script** `scripts/recovery-setup.sh`: install, check-reader, switch-archive (the only PostgreSQL
  change: `ALTER SYSTEM` + reload, **no restart**, the old step saved and put back by itself if the proof fails),
  rollback-archive, base, base-schedule, drill, status, outside-check. The platform update changes no PostgreSQL setting.
- **Also fixed, found on the same path:** Settings › Update showed "Back up database: DONE" when the dump had failed
  (the job printed its error inside the result), so an update that changes the database could go ahead without a backup.
- **Correction to the audit:** "no disk alert reaches a person" was too strong. The collector already raised an hourly
  DISK warning for the market-data volume at `md_disk_warn_pct` (85) to Data integrity subscribers. Missing were: a
  critical level, the backup and database volumes, inodes, any alarm while the database or collector was down, and
  "once, then recovered". That hourly warning is unchanged.
- Not in this release, by the owner's rule: switching expiry on (separate approval after a good drill and a reviewed
  report); collection-plan resume after a disk pause (L-01); off-site copy of base backups and the archive (decision).
- Docs: BACKUP_RESTORE (section 3 rewritten), infrastructure, operations-runbook, market-data; reference regenerated.
- Not verified: PostgreSQL 18 (the server's version; the real-cluster tests and the full set-up rehearsal ran on
  PostgreSQL 16); the live server (no evidence output received yet: archive size, database size and free room decide
  whether a second base backup and a drill fit); delivery of alerts to real channels; the live site after deploy.
  Next: the owner runs the update, then the six set-up steps one at a time.

## [1.45.0] · 2026-12-22 · Agent: Claude
The detailed edition of the manual starts with Signals and Signal cockpit (owner, 22 Dec 2026: "still it's incomplete …
proceed to build in detail"). Measured before: 230 of 236 sections of the screen pages had 30 words or less. MW-105, DEC-209.
- **Signals (13 sections) and Signal cockpit (6 sections) rewritten from the screens and the code**: what each section is
  for, every control and field, every status and result, the calculation, worked examples, steps, common errors. Numbers in
  the examples were calculated with the platform's own functions.
- **New drawings for every page:** bar charts (```` ```chart ````) and price ladders (```` ```levels ````).
- **"Needs detail"**: a screen page with a section under 60 words can no longer show "Up to date". Shown on the page, in
  Manual › Documentation health (with the number of short sections) and in Infrastructure › Health. 18 pages have it now.
- **By role:** both pages need `strategy.view`; steps for approving plans, promoting, editing and settings appear only for
  people with that permission.
- **Corrected** in the first edition: table names of the cockpit, where "Watch (ask me)" is, "Add watch" (not "Save watch"),
  who can promote (proof is shared, so the platform's organisation).
- Manual screen: the page list stays in view on long pages; links and charts fixed on phones.
- Found while documenting, **not changed** (documented as warnings; owner to decide): a Shown plan never expires and can
  still be approved at an old bar; the setting "kelly fraction" has no effect on size.
- Docs: signals, cockpit, formula-to-live, roles, maintaining-the-manual, operations-runbook.
- Not verified: the live site after deploy. Next: the other 18 pages, in trading order.

## [1.44.0] · 2026-12-18 · Agent: Claude
The manual: one source of truth for every operator, inside the app, for each person's role, kept current without ever
blocking a release (owner, 18 Dec 2026: "in detail documents … every item in left bar … perticular operator sees what
belongs to him … documents must update without fail … non of the existing should block"). MW-104, DEC-208.
- **Manual in the left bar** (book icon) and **📖 in the top bar**: opens the page of the screen you are on, at the
  section you are on. Index grouped Start · Guides · Pages · Reference, search, one page at a time.
- **Pages drawn clearly** (no new library, never raw HTML): headings, numbered steps, tables, call-outs (note, tip,
  careful, steps), **flow diagrams** (boxes and arrows), structure trees, links to other pages (`manual:`) and to screens
  (`app:`). **On screen now**: each page lists its screen's live sections, each ✓ described or not yet.
- **Content, first edition** (`docs/manual/`): Start here; guides — Architecture, One trade end to end, Roles and what
  each person sees, From formula to live trade, Operations runbook (platform), Developer guide (platform), Maintaining
  the manual (platform); **a page for every left-bar item** (20) with At a glance, Who sees what, Structure, every
  section (from the screen's own hints), Workflows with the exact button names, Settings, How it works, Troubleshooting,
  Related. Basic first, advanced last.
- **Reference generated from the code** (`scripts/docs_generate.py`): screens and sections, permissions and every API
  route, the 81 formulas, default settings and server switches, background jobs and tables, the design documents in
  `docs/` (all kept, listed).
- **Each person sees their own** — filtered on the server (`/api/manual`): audience (everyone, platform, firm,
  individual), permissions, and `:::platform` / `:::firm` / `:::individual` / `:::perm …` blocks inside pages. A page
  you may not read answers like one that does not exist; search never finds it.
- **Never blocking, always visible:** each page names the code it describes; `scripts/docs_status.py` marks pages whose
  code changed after them **Review pending** (with the changes since) on the page, in Manual › Documentation health and
  Infrastructure › Health › Documentation. `release_check.py` prints both scripts' results as information only.
- **Report wrong or missing** on every page (table `doc_feedback`, migration 120, audited); the developer closes reports
  in Documentation health.
- AGENTS.md: update the manual pages of every screen you change; "Docs:" line in the CHANGELOG entry.
- Web server: `/api/manual` added to the routes Caddy sends to the API (`deploy/workstation.Caddyfile`).
- Test fix (all branches): the options-risk test used an expiry of test clock + 30 days = 18 Dec 2026, expiry day, when an
  option cannot be priced; it now counts from the later of the test clock and today.
- Docs: all pages new in this release.
- Not verified: the live site after deploy. Next: the nightly documentation run (a scheduled task) if the owner wants it.

## [1.43.3] · 2026-12-18 · Agent: Claude
Pages slow (7-26 s) although each request alone answers in 0.3-0.6 s (owner, 17-18 Dec 2026: "web page loading slow",
Access, Notifications). MW-103, DEC-207.
- **Cause, measured on the live server.** One person's parallel requests queued on their own session row: every
  signed-in request ran `UPDATE cfg_sessions SET last_seen_at` and held the row while its sign-in checks ran (17 queries
  waiting on that lock at once). Background work in the same process (intelligence refresh, risk monitor) kept the API at
  80-120% CPU for about 12 s, so each holder was slow to let go.
- **Sessions no longer lock per request.** The session is read without a lock; last_seen_at is refreshed at most once a
  minute, as the last step, and never waited for (SKIP LOCKED). Idle time-out unchanged (it is in minutes).
- **Notifications send one message per transaction.** The sender kept one transaction open for 20 s and more while
  Telegram and e-mail answered (seen live); now each message holds only its own row while it is sent.
- **Every API request is timed.** A `Server-Timing: app;dur=…` header, a log line for any request over 1 s
  ("Slow request: GET /api/… took N ms"), and an in-memory record of the last 15 minutes (no database write per request).
- **Infrastructure › Health › Responsiveness:** web requests (count, median, 95th percentile, slowest, number over 1 s),
  the five slowest paths, API process CPU, database waits now (running, waiting on a lock, idle open transactions and
  the longest), and **Background jobs**: where the intelligence engine, risk monitor and strategy monitor run (inside the
  web API or their own process, with the setting to move them out). The intel and risk services are listed under
  Services when they are switched on.
- **Signed out, Access says so** ("You are signed out. Sign in to see Access." with a Sign in button) instead of
  "Loading Access…" for ever.
- Operations done with the owner on 18 Dec: `COREI_INTEL_SERVICE=on` and `COREI_RISK_SERVICE=on` (API CPU fell from
  80-120% to 0-40% during page loads).
- Not verified: the live site after this deploy.

## [1.43.2] · 2026-12-17 · Agent: Claude
Notification tests: one test per provider, a visible box, the result beside the button (owner, 17 Dec 2026: "empty box
not look like input box, give separate test now button for telegram, and email, with its necessary input box with
information"; "polish visual, alignment"). MW-102, DEC-206.
- **Platform › Notifications.** Telegram and E-mail are two blocks. Each has its settings on an aligned grid (labels on
  one line, the hint beside the label, examples marked "e.g."), its own Save and its own test row:
  - **Test Telegram**: Chat id (a numeric id or @channel, with how to find it) and **Send test message**.
  - **Test e-mail**: Send to (an e-mail box) and **Send test e-mail**; Enter sends.
  - The result shows beside the button: ✓ green when sent, ✕ red with the server's own reason. A test is off until the
    provider is saved, and says so.
- **The real reason reaches the screen.** A failed test answered 502, which Cloudflare replaces with its own "Bad
  gateway" page, so a refused password showed nothing useful. It answers 422 now with "Not sent: <reason>". An e-mail
  test without one address is refused before anything is sent.
- **Messages had their colours swapped** on My notifications, Platform › Notifications and Sign-in security (a success
  showed red, an error green). Fixed.
- Nothing removed: the same providers, fields, secrets handling and deliveries table.

Tests: `test_notifications.py` (`test_platform_test_send_shows_its_reason`: 422 with the reason, address check, success
for e-mail and Telegram, a customer owner refused); whole backend suite; UI type check and build; density check.
Seen on a local copy (screenshots): the empty state, the saved state, a failed test with its reason beside the button.
Not verified: a real send from the new screen on the live server (the e-mail service itself was proven on the server
the same day with `SAVED and SENT`).

## [1.43.1] · 2026-12-17 · Agent: Claude
Formula proof made clear, and proven formulas visible on every instrument (owner, 17 Dec 2026: "cant understand the
process is completed or not … Run now doesnt show any click effect"; "I dont see CAMARILLA or proven · t 6.8"). MW-101,
DEC-205.
- **Signals › Formula proof is one page in three steps.**
  - 1 · Pick: the instrument from a list (with how many formulas are proven there), the timeframes as ticks that show the
    stored history (bars and since when; too little history is greyed out with **Load history…**), and the formulas
    (all / only my library / pick).
  - 2 · Run: **Run research** answers at once (Started: …), shows a banner with a progress bar and the step it is on, and
    cannot start a second run while one is running. At the end: Done in N s · N proven (which, with t) · N close · N need
    data.
  - 3 · Results as cards grouped by what to do: Proven, waiting for approval · In use (Production) · On watch · Close to
    passing (and the one or two tests missed) · Not proven (folded) · Need data the platform does not collect (folded).
    A card opens the formula card (evidence, Promote, Watch, Retire).
  - Every run and every cell stay under **Every run and every cell (advanced)**. Nothing removed.
- **Research runs report progress.** Each run records the instruments, timeframes, number of formulas, step done/total,
  the step it is on, the proven cells and the close misses (`truth_runs.stats`). `GET /api/cockpit/history` gives the
  stored bars per timeframe for an instrument.
- **Explain an instrument shows proven formulas even when they are not in your library.**
  - Groups: Proven here (Production and Validated, strongest first) and My library, with a filter All / Proven here /
    My library / Not measured. A proven formula outside the library is marked "not in my library".
  - The composite (consensus) still counts only your library, as before.
  - **Add to my library** on the formula card (risk approver, with a reason) adds the formula exactly as it was proven:
    the formula's default parameters and the research threshold (40). A second add is refused (409).
- Not verified: the live site (deploy pending). Next: promote Nifty Bank CAMARILLA M15; Nifty 50 backfill; Part B4.

## [1.43.0] · 2026-12-16 · Agent: Claude
Notifications to each person, codes for recovery and step-up, and sign-in under the developer's control
(design `claude/notifications-telegram-email-design-2026-12-16.md`; owner's decisions of 16 Dec 2026).
- **Fixed: alerts could reach another organisation.**
  - A background job (no organisation in its session) sent alerts to every organisation's channels, and the daily
    expiring-accounts check listed every organisation's accounts in one message.
  - Each alert now belongs to one organisation (the session's, else the account's, else the home organisation) and goes
    only to that organisation's channels and people.
  - The expiry check sends one message per organisation; escalation stays inside the organisation.
- **Each person's own Telegram and e-mail.**
  - One COREI Telegram bot for the installation (Platform › Notifications).
  - A person connects their chat in Access › My notifications with a one-time link or QR code (10 minutes, single use).
    The bot matches it, so nobody types chat ids.
  - Extra e-mail addresses are verified by code.
  - If the bot is blocked, the contact is marked disconnected and the person is told by e-mail.
- **What reaches whom.**
  - Every alert also goes to the organisation's people who may see it: an account's alert only to people allowed to view
    that account, checked when it is queued.
  - It reaches them on their channels by their choices: categories × Telegram/e-mail, accounts, minimum severity, quiet
    hours.
  - Security and Platform categories cannot be turned off; critical alerts ignore quiet hours.
  - New sign-ins are announced on every connected channel.
  - Everything also lands in the person's inbox in the top-bar bell (with mark as read).
- **E-mail service on screen** (Platform › Notifications):
  - SMTP server, port, user, password (encrypted), sender and STARTTLS — your own server or SES / Postmark / SendGrid SMTP;
  - the server's COREI_SMTP_* settings remain the fallback;
  - test sends for e-mail and Telegram, and the delivery log across organisations.
- **Codes for recovery and step-up only** (never at sign-in).
  - Step-up: for a person without an authenticator, a code sent to their Telegram or e-mail. Single use, tied to the
    session, 5 minutes (10 for e-mail), 5 tries, 3 sends per 15 minutes.
  - **Lost authenticator** (sign-in › "Lost your authenticator?"): the password plus a separate code on each connected
    channel create a request.
  - The organisation's owner (Access › Two-factor recovery) or the developer (Platform › Sign-in security) approves it at
    once; nobody approves their own.
  - Approval removes the authenticator and ends sessions; the person sets it up again at sign-in.
- **Sign-in under developer control** (Platform › Sign-in security):
  - the platform floor for two-factor — **Everyone** by default (owner's decision);
  - developer logins always use two-factor;
  - days a new person may wait, and the step-up and recovery code rules;
  - the sign-in monitor (sign-ins, failures, locks, recoveries, logins without two-factor);
  - an emergency "end every session".
  - An organisation can be stricter than the floor, never weaker.
  - Kept open, not built: limiting sign-in to allowed networks for the whole installation, or putting COREI behind a VPN
    or access proxy.
- **After this update everyone — including the developer — sets up the authenticator at their next sign-in** (QR code,
  then 10 recovery codes). To delay it, set "Days a new person may wait" or the floor in Platform › Sign-in security.
- Not built in this release (next): escalation until someone acknowledges a critical alert, the approver readiness gate,
  scheduled reports, WhatsApp/SMS/push, read-only bot commands.
- The web server routes `/api/notifications/*` (deploy/workstation.Caddyfile; the deploy script applies it).
- Tests: `backend/tests/test_notifications.py`; the shared test fixture keeps the floor neutral for older tests.

## [1.42.0] · 2026-12-16 · Agent: Claude
Fixes from the option-chain and individual-login audit of 16 Dec 2026 (`claude/option-chain-and-individual-audit-2026-12-16.md`).
- **A customer never sees another organisation's option chain.** Stored chain reads and scheduled reads now belong to
  the organisation of the account that read them (migration 118, row security). "Stored reads only" returns your own reads;
  history, term structure, levels, the forecast report and the strategy builder follow. Signal labels and basket exit
  checks (background jobs) use the signal's or basket's own organisation's reads. Existing reads belong to the home
  organisation. Owner's decision assumed: each organisation reads through its own broker accounts; nothing is
  re-shared from another organisation's broker feed (exchange data rights).
- **Option chain › Source** replaces "Read with": only your accounts that can read a chain (provider shown; "login
  needed" and planned providers marked), "your stored reads only", and **Auto** — your sources in the order set in
  Access › Settings › Trading & screens › Option-chain sources, falling back to the next when one cannot read. The
  contract-sync picker lists the same accounts.
- **Freshness on every read:** the bar shows LIVE / MARKET CLOSED / STALE, the full date and time (IST), the provider and
  the account, and why a read is stale. The strategy builder will not price on a stale read unless you tick "price on
  it anyway". Failing scheduled reads (e.g. an expired daily login) are shown on the Option chain bar. Term structure
  greys rows from an earlier day than the newest read and shows each read's source; history carries source and account.
- **Exchange rules are shared reference data:** every organisation reads the platform's dated rules (lot size, expiry
  weekday, freeze), so a customer's F&O order check has its lot size again; an organisation may add its own rule (it wins
  on the same date). The rules table says who keeps each rule.
- **The NSE participant-OI upload is the platform's** (it sets the gamma sign for everyone); chain-history import is
  per organisation.
- **Set-up gates' 30-second cache is per organisation** (one organisation's gate state could answer for another's order
  check for up to 30 s).
- **Individual screens:**
  - a customer's Home set-up path leaves out the provider catalogue and sends people steps to Access › Team, as does the
    top bar's "People and alerts";
  - an advanced screen opens when a set-up step or problem links there;
  - Monitor shows the organisation's problems without the server health checks;
  - Home › Trading flow hides the build counters;
  - the Setup header names the organisation, not the classic roles.
- Not done: a second option-chain provider (Dhan / Fyers / Zerodha — needs real credentials to build and test); a
  licensed shared vendor feed (owner's decision D1); the Execution "today (UTC)" day boundary.
- Correction to the audit: the expiry list was not out of order — it lists weekly expiries, then monthly ones.
- Tests: `backend/tests/test_oc_ownership.py` (row security as in production: a non-superuser role).

## [1.41.0] · 2026-12-16 · Agent: Claude
Part B3 of the alignment plan: Signals is the home of formula proof, and a formula's status shows wherever it is listed.
- **Signals › Formula proof** (Work) and **Signals › Proof settings** (Configure): the research runs, every formula ×
  instrument × timeframe with its status, its card (evidence, Promote / Watch / Retire) and the settings, in the home of
  formulas. The Signal cockpit's Research factory and Research settings are the same screens (one implementation,
  reachable from both); the cockpit's "Open in its home" now opens Signals › Formula proof (MW-98, DEC-202).
- **Proof chip everywhere a formula is listed**: Signals › Explain an instrument (each formula card) and Rank every signal
  (new Proof column) show "proven · t 4.2", "not proven", "on watch", "production" or "not measured" for the focused
  instrument and timeframe; a click opens the formula's card in place. Hover shows t, edge, signals and TP1 vs random.
- `GET /api/cockpit/truth/status?account_id&symbol&tf`: each formula's status on one instrument × timeframe (read-only,
  strategy.view), one call per screen.
- Tests: UI (Signals lists Formula proof and Proof settings; the Rank row shows "proven · t 4.2" and opens the card for
  that formula; one status call for the focused instrument); DB (status endpoint returns the promoted cell, empty for
  an unresearched timeframe, readable by an observer).
- Next (B4): Strategy Studio starts from proven formulas, the Brain as a blend option, the filter NaN fixed.

## [1.40.9] · 2026-12-16 · Agent: Claude
- **A cockpit plan uses the stop research measured, and a losing plan is never a TAKE** (owner's server, 15 Dec: the
  EURUSD H1 watch offered TAKE BUY, TP1 55 %, with a 34-pip stop and a 12-pip TP1; the plan's own expected result was
  -0.03 R a trade). The probabilities come from research at the learned stop (about 0.9 ATR) but the plan placed its stop
  at the recent swing, capped at 3 ATR. Now:
  - the stop is the learned one by default (`sl_mode` LEARNED); the swing stop stays available as `sl_mode` STRUCTURE
    (Research settings › Plan);
  - `plan_gate`: the plan re-measures the views' history at its own stop and targets, and a TAKE whose own expected
    result is not above `min_plan_r` (default 0) becomes SKIP with the reason (MW-97, DEC-201).
- Migration 117 expires cockpit decisions still pending (made with the swing stop).
- Test fix: the F&O coverage test used the CI machine's UTC date while the app counts days in India time; it failed
  between 00:00 and 05:30 IST (CI of this PR, 01:30 IST). It now uses the India date (reproduced with TZ=UTC).
- Tests: plan stop equals the measured 0.92 ATR with a far swing low (the old code gives 3.0, as on the server); the swing
  stop is still available; the gate turns a -0.03 R TAKE into SKIP, keeps +0.08 R, honours min_plan_r.

## [1.40.8] · 2026-12-15 · Agent: Claude
- **The live cockpit reads the market's real clock** (found on the owner's server, 15 Dec). Research on 1.40.7 was clean
  (EURUSD H1, 8 years: CAMARILLA t 6.75, CONNORS_RSI2 5.11, CPR 3.52, TSMOM 3.33), but the cockpit's last H1 bar was
  16:45: `on_grid` chose the most common start, and in the newest 3 000 bars the copy stored 45 minutes off outnumbered
  the correct one. The grid is now the market's clock: a session market keeps the exchange's session grid (NSE H1 at
  09:15 IST); elsewhere the most common start on a whole or half hour wins (a broker's H4/D1 on its server hour stays);
  only when no bar sits on one does the count decide (MW-96, DEC-200).
- **Plans made on the wrong grid expire**: migration 116 expires every PENDING cockpit decision (state_reason says why);
  placed, rejected and closed decisions are untouched; the next closed bar makes a new plan.
- Tests: a larger :45 copy loses to the :00 clock; an H4 broker grid at 02:00 is kept; NSE keeps 09:15 against stray
  :00 bars; migration 116 expires only PENDING.

## [1.40.7] · 2026-12-14 · Agent: Claude
Part B2 continued: clean bars before anything else (owner's server, 14 Dec).
- **Research no longer reads bars that hold the next hour.** EURUSD H1 held 6 201 broker bars stamped at :45 (Dec 2025 -
  Dec 2026) beside the correct :00 backfill of the same year: an earlier backfill ran while the broker clock was
  mis-measured (2 h 45 m instead of 2 h). The nightly run of 13 Dec read both, so a bar already contained the next hour's
  prices: 13 formulas "validated" at t 28-56 (TP1 hit 83 % against a 48 % baseline; eight clean years gave at most t 5.9).
  Research, the cockpit and every screen built on `engine.choose` now read only the series' own grid: `engine.on_grid`
  leaves out broker bars whose start is off the most common offset (nothing is deleted) (MW-95, DEC-199).
- **False validations cleared**: migration 115 returns every Validated or Watch formula to Candidate with a status-log row
  (actor migration-115); Production is left as it is. Re-run research after deploying.
- **The broker clock is measured only when it makes sense**: a clock offset from ticks is accepted only within 3 minutes of
  a whole or half hour (`collector.clock_offset`); otherwise the offset is kept and a CLOCK_UNSURE warning is recorded.
  Before, any measurement was rounded to 15 minutes, and a 45-minute-old tick on a closed market became the clock.
- **Cockpit EURUSD H1 "Internal Server Error" fixed**: the Brain multiplied a float by a stored numeric (Decimal) baseline
  once validated cells existed; cell numbers are converted where they enter the Brain. The ASK watch failed the same way.
- Tests: off-grid bars left out (and a 09:15 session grid kept whole); clock offset accepted only near a whole/half hour;
  the Brain accepts Decimal inputs (reproduces the server's TypeError on the old code); migration 115 resets Validated
  and Watch, keeps Production, logs each change.
- Not done here: the off-grid bars stay in the table (left out on read); a Market data quality finding and an archive of
  them are proposed for B3.

## [1.40.6] · 2026-12-14 · Agent: Claude
Part B1 of the alignment plan (Part A map: project doc `claude/part-a-platform-map-2026-12-14.md`).
- **The cockpit no longer slows the site every minute**: a watch ran the full view (every formula on 3 000 bars, about
  7 s of CPU inside the web process) on each one-minute loop and only then saw there was no new bar; on 14 Dec simple API
  calls took 6-9 s with one EURUSD H1 watch active. One indexed lookup of the newest bar now decides first
  (`cockpit._no_new_bar`); the view runs only when a new closed bar can exist (MW-94, DEC-198).
- **Opens on the right instrument**: the instrument list is sorted researched-first and each entry says "N proven",
  "researched" or "not researched"; the cockpit opens on the link's `?target=`, else the last one used, else the most
  proven. Before, it opened on the first plan by account id (EURUSD-VIP, never researched), and research was run on it
  twice by mistake on 13 Dec.
- **No blank screen**: "Calculating every formula on EURUSD H1… (about 5-10 s)" while the view loads.
- **No dead clicks**: research cells, the Brain's views and every formula row open the formula card (status, evidence,
  Promote / Watch / Retire); the card opens above and scrolls into view.
- **Links to every home** on the instrument cockpit and research factory: Market data (plans), Signals (explain an
  instrument, signal research), Strategy deployments, Execution decision queue, Risk limits, kill switches.
- **Research history is no longer deleted every night** (B2, found 14 Dec): the nightly archive moved every bar older
  than a plan's bars_hot_days (365) to files and deleted it, for every timeframe. That is why H1/H4/D1 never held more
  than one year, and the eight years backfilled on 13 Dec were removed at the next run (02:30 IST). Only bars of
  `md_bars_archive_max_minutes` or fewer are archived now (new setting, default 5: S1, M1, M5; 0 = none); M15 and above
  stay (about 10 MB per instrument for eight years). Migration 114. After deploying: queue the H1/H4/D1 backfills again.
- Tests: archive keeps M15-D1 and archives M1/M5 (fails on the old code); 0 archives no bar.
- Tests: UI (researched instrument first and labelled, seven home links, Brain view and research cell open the card for
  that cell); DB (watch skips until a newer bar or M1 hour exists; targets sorted by proven formulas).

## [1.40.5] · 2026-12-13 · Agent: Claude
- **Research runs in about a minute per instrument and timeframe on years of history** (owner, 13 Dec: EURUSD H1 run on
  61 364 bars still RUNNING after 15+ minutes on the server). Profiled: two steps grew with the square of the history:
  the path model in walk-forward filtered every training event again for each prediction, and SEASONALITY recomputed
  the sd of all past returns on every bar. The path model now counts each path prefix once per fold (`PathModel._index`);
  SEASONALITY keeps running totals (Welford sd, per-day sum and count). Measured here: 61 000 H1 bars, all formulas,
  51 s (12 000 bars: 26.7 s before, 9.5 s after) (MW-93, DEC-197).
- **A fill more than about 24.8 days after sending is recorded** (found by this PR's CI on 13 Dec: three amendment tests
  failed with "integer out of range"). `oms_fills.latency_ms` is 32-bit; a limit order filled later than that (or a fill
  stamped before sending) failed the whole fill write with a 503. Such a value is not a latency: it is now left empty
  and the fill is recorded. The tests' fixed clock (18 Nov) crossed the limit on 13 Dec.
- Same results: predictions equal the old rule to 1e-12 (walk-forward max difference 6e-15); SEASONALITY scores equal.
- Tests: a fill 40 days after sending and one stamped before sending are recorded with latency empty (fails on the
  old code); the indexed model matches the old level-by-level filter; walk-forward on 30 000 events and SEASONALITY on
  30 000 bars each under 5 s (both fail on the old code).

## [1.40.4] · 2026-12-13 · Agent: Claude
- **Upstox history backfill of H4 (and long minute ranges) works** (owner, 13 Dec: Nifty Bank H4 backfill "failed:
  BadRequest: Upstox HTTP 400: UDAPI1148 Invalid date range"). The collector asks 1 000 bars per request; for H4 that is
  about 166 days, while Upstox V3 allows one quarter per request for hours (one month for minutes 1-15, one quarter above
  15, one decade for days). The Upstox reader now splits every history request into windows inside those limits
  (`span_days`, `windows`) and keeps one bar per time (MW-92, DEC-196).
- Test: the fake Upstox server refuses ranges over its caps exactly as Upstox does; an H4 backfill of 6+ months now
  arrives in quarter windows with no gap (the old reader reproduces UDAPI1148); the windows cover 2000-2026 for every
  unit with no gap or overlap.
- To do on the server after deploying: queue the failed Nifty Bank H4 backfill again (Market data › Backfill).

## [1.40.3] · 2026-12-12 · Agent: Claude
- **Background tabs load nothing until they are shown** (owner, 12 Dec: pages still slow after 1.40.2). Measured on
  1.40.2 in the owner's browser: page 0.16 s and the app from cache, but every page sent about 100 API requests in its
  first 12 s (median 1-2 s, Risk 2 s): the data of every open tab, shown or not (Market data asked for strategy cases,
  Risk and post-trade). `useData` (StageShell) and the boards' `usePoll` now wait until their workspace is first shown;
  once shown a tab keeps its data and polls only while visible, as before (MW-91, DEC-195).
- Test: a group with Overview shown and Risk, Post-trade, Portfolio behind it asks nothing for those three; clicking Risk
  loads it.
- **Research reads every stored bar** (owner, 13 Dec: first EURUSD H1 run ended with 0 Validated). The run read only
  the newest 3 000 bars (about six months of H1): the best EURUSD formulas made +0.25 to +0.33 R after costs on 66-105
  events but could not reach t 3.0. New research setting `history_bars` (Factory group, default 0 = every stored bar,
  otherwise the newest N); the cockpit view and the live check keep their usual window. The owner is backfilling years of
  H1/H4/D1 (Market data › Backfill) so research has more than one year (MW-91, DEC-195).
- **Order tests no longer depend on the wall clock**: five tests (algos ×3, tickets, cockpit factory) skipped only on
  Saturday/Sunday but failed on Friday after the 22:00 UTC FX close (CI of this PR, 11 Dec). They now pin market hours
  open, as `test_paper_trade_end_to_end` already did, and run every day.
- Test: research reads 3 500 of 3 500 stored bars (or the newest 2 500 when set); the cockpit keeps at most 3 000.
- Network, for the owner: the server is in London (Cloudflare `colo=LHR`, Hostinger IPv6); the owner's browser enters
  Cloudflare in Singapore (46 ms), so each request crosses Singapore to London (about 0.25 s idle, more under load).
  Screens that build their requests themselves (not through `useData`/`usePoll`) still load in the background: next
  step if needed.

## [1.40.2] · 2026-12-12 · Agent: Claude
- **Requests no longer pile up when the network is slow** (owner, 12 Dec: "only Command view is ok, all other pages
  loading taking time"). Measured in the owner's browser on Cockpit: Cloudflare's edge (Singapore) answers in 46 ms, but
  every request that reaches the server waits ≈1.4 s at idle; the screens kept polling the same data faster than that
  (market watch `md/latest` every 1.5 s, boards, each panel's `access/me` and session check), so in 90 s the page sent
  141 requests with a median of 24 s and every screen waited behind the queue. `api()` now joins a GET that is already on
  its way to the same path (each caller gets its own copy); writes are never joined (MW-90, DEC-194).
- Test: a window with four workspaces and 300 ms answers never has the same GET on its way twice (before: `access/me`
  ×5, `operator/session` ×3, `md/latest` ×2).
- Not fixed here: the ≈1.4 s per request between Cloudflare Singapore and the server (network route; owner to check).

## [1.40.1] · 2026-12-11 · Agent: Claude
- **The workstation loads fast again on repeat visits** (owner, 11 Dec: "webpage loading taking too long"). Measured:
  backend 0.08 s, Caddy 0.03 s, server→Cloudflare→server 0.19 s for the whole app, but the owner's browser received the
  files at about 5–25 KB/s, and every file was sent with `Cache-Control: no-store`, so the 2.9 MB app (≈780 KB
  compressed) was downloaded again on every load (about 2 minutes before the screen appeared). The Caddy site now
  compresses the page and its files (`encode zstd gzip`, static files only) and lets the browser and Cloudflare keep
  `/assets/*` for a year (`public, max-age=31536000, immutable`): these names carry the content hash, so a release brings
  new names. `index.html` and every API answer stay `no-store`, so a release is seen on the next load (MW-89, DEC-193).
- **Sign-in after an expired session no longer floods the server**: every open workspace shows its own sign-in form and
  each asked for the sign-up options and the legal links (≈25 requests in one second in the server log); they now share
  one request per path for a minute (`Access.tsx` `usePublic`).
- Not verified: the Caddy config was not run here (no Caddy binary in the build workspace); the deploy script validates
  it with `caddy validate` and restores the previous file if that fails. The first load after each release still
  downloads the whole app once: splitting the app so a workspace loads when opened is proposed (MW-89 open part; the
  UI tests load one script and need a test build first).

## [1.40.0] · 2026-12-11 · Agent: Claude
- **Platform lock-down: a customer owner no longer reaches installation-wide actions** (owner, 11 Dec, after the audit
  of the individual login "Somashekar NS": "user have many access which they should not be"). Root cause: an owner of a
  personal organisation is given the classic roles (Administrator, Risk approver, Trading operations) so their own
  trading works, and many installation-wide endpoints only asked for those roles. The server now has one list of
  installation-wide actions (`access/gate.py` `PLATFORM_ONLY`) checked at sign-in level for every request: platform mode,
  software update, the order-sending master switch, the bridge tunnel, market-intelligence settings, indicators, events
  and refresh, trading settings, FX rates, reference data (holidays, fees, corporate actions), setup policy, governance
  rules, risk and SPAN settings, strategy-intelligence settings, the market-event calendar, archive/backup jobs, and
  (from 1.39.0) the Signal Truth settings, a truth cell's status and the cockpit loop for everyone (running research
  stays open: its results are measured, not chosen).
  Reading settings stays open. The Permission map now says "no" for these, and marks them platform-only.
- **Customer data is per organisation**: watchlists, intelligence rules and their fires, option-chain plans (journal)
  and governance evidence gain an organisation column with row security (migration 113); names are unique per
  organisation. Platform problems (backups, data integrity, LIVE readiness, order sending, market data) are no longer
  listed on a customer's Home; the credential-key message no longer shows server commands to customers.
- **Each organisation stops its own orders**: Access › Settings › Trading & screens › "DEMO/LIVE orders may be sent"
  (closing positions still works). The installation's master switch stays with the platform team and is shown
  read-only to customers in Setup › Order sending.
- **Rename a login**: Platform › Logins › Rename login (the developer, any login) and Team › person › Rename login (an
  owner, for logins that belong to their organisation). Reason required; sessions end; the audit and
  `cfg_user_renames` keep old → new; refused while the old name has pending role proposals or change requests. The
  login page lists former logins.
- **Screens by who is looking** (`ui/src/audience.ts`): Infrastructure (System), Setup › Platform mode, Database, Users
  & roles (old screen), Gates & overrides and Market data › Archive are for the platform team; the catalogue
  (Instruments, Symbol mappings, Reference data, Provider capabilities, FX rates), Collection plans, Backfill and Gaps
  are "advanced"; Roles, Groups and Import are for firms. New setting Access › Settings › "Show advanced screens" (on
  for firms, off for individuals and families) brings them all back: nothing is deleted. Customers no longer see the
  PROD · TEAM chip, the installation banners, the "Choose how this installation runs" next step, or the version,
  commit and schema on Home.
- **Repairs**: an invited owner is stored as owner (membership kind; existing ones repaired by migration 113); an
  owner invitation fixes the login chosen by the developer, so a different (mistyped) login is refused and the
  sign-up form shows it locked — the root cause of `somashwkarns`; a login flag and warning "owner without e-mail".
- Tests: `backend/tests/test_platform_lockdown.py` signs in as an individual owner and calls every route in the list
  (all refused), checks per-organisation watchlists, the organisation's order switch, the fixed invitation login and
  owner kind, and renaming. DEC-192, MW-88.
- Not done in this release (proposals from 11 Dec, waiting for the owner): "New client" naming, sign-up with developer
  approval, three ways to create a login with a copyable Login details card; the live backup failure under row
  security. After deploying: rename `somashwkarns` → `somashekarns` in Platform › Logins.

## [1.39.0] · 2026-12-11 · Agent: Claude
- **Signal Truth Engine, Combination Brain, Instrument cockpit and Command view** (owner, 11 Dec: "build all above … every
  feature, option, control, setting" — the designs `claude/signal-truth-engine-and-combination-brain-2026-12-11.md` and
  `claude/signal-cockpit-and-command-view-2026-12-11.md`; MW-87, DEC-191).
  - **Truth Engine (Step 2, seven layers)** `trading/truth_events.py`, `truth_context.py`, `truth_stats.py`, `truth.py`:
    events, not bars (entry / flip / strength step, hysteresis) with uniqueness weights; every event replayed as a real
    trade from the next open (SL, TP1 part with break-even, TP2, time-out; stop first on a bar touching both; spread,
    slippage, commission) and on the opposite side for the random-direction baseline; a context fingerprint of 14
    features (market state with/against, volatility, session by market, day, expiry day and news window from the event
    calendar, higher timeframe, key level, round number, related market, spread, since last signal, score speed);
    empirical-Bayes shrinkage along a path (all instruments → asset class → cell → strength → state → volatility →
    session) stored as a count tree; purged and embargoed walk-forward with reliability bins, ECE and Brier; edge over
    random with a weighted t; Benjamini–Hochberg q across the run; stability by year and state; SL/TP1/TP2 learned from
    MAE/MFE; when it works / fails. **Research factory**: nightly (and on request) for every signal formula × collected
    instrument × timeframe, statuses NEEDS_DATA / CANDIDATE / VALIDATED / PRODUCTION (a Risk approver only) / WATCH /
    RETIRED with written rules and an insert-only log. **Live truth**: each live prediction stored and resolved from later
    bars; a sequential z-test puts a drifting formula on Watch and drops every AUTO watch using it to ASK.
  - **Combination Brain (Step 3, eight mechanisms)** `trading/brain.py`: groups learned from the formulas' score
    correlation (independent views counted), market-state specialists (a view is muted where it is not proven or not
    above its baseline), meta-labelling (L2 logistic in time order, used only when it beats the base rate on the last
    30 %), ABSTAIN on confident disagreement, weights from recent edge shrunk to long-run and capped at 40 %, the selection
    rule tested for k = 1/2/3/5 with deflated Sharpe and PBO, portfolio currency/asset budget, contributions in
    percentage points and what would change the decision; size multiplier = fractional Kelly × confidence × portfolio.
  - **Instrument cockpit** (`trading/cockpit.py`, new view Signal cockpit): every signal formula with evidence grade
    (A/B/C, sources, overridable), strength, status and its probabilities in conditions like now with cases and borrowed
    share; the Brain; the plan — entry (market or limit at the formula line), SL (structure, never tighter than the
    learned stop nor wider than the cap), TP1 (learned or the nearest level), TP2, the odds of each level at exactly these
    distances, size from risk % × multiplier cut by the account limits, two legs; the chart with past outcomes and the
    plan levels; a formula's truth card (outcomes with bands, calibration, lifts, years, events, status history,
    promote / watch / retire / reset); filters now. **Watches**: SHOW / ASK / AUTO per instrument × timeframe (AUTO only
    with every voting view in Production; broker AUTO only after live decisions without drift; AUTO waits while the
    runtime is paused); **Decisions**: held plans approved (two COCKPIT orders through oms.place, risk and kill switches
    always apply) or rejected; expiry. **Research factory** and **Research settings** (every parameter, versioned,
    audited, admin) and **Evidence grades** screens.
  - **Command view** (`command_view.py`, new view): Needs attention first (Home's list plus broker logins, loss-limit use,
    kill switches, unknown and held orders, breaks, cockpit plans, truth cells on Watch, drifting strategies); five lenses
    over every account in the person's scope — by person (holder groups, logins), broker (connections, logins, rejects,
    feeds), strategy (runs with drift, watches), risk (accounts × limits heat map), execution (one blotter, unknown first,
    slippage, held plans) — an account drawer (risk & limits, portfolio, execution, strategies, activity), columns,
    filters, saved and shared views.
  - Migration `112_signal_truth_cockpit.sql`: truth_settings, truth_runs, truth_cells, truth_status_log (insert-only),
    cockpit_watches, cockpit_decisions, truth_live, ops_saved_views (organisation tables with tenant fill and RLS); order
    source COCKPIT. `deploy/workstation.Caddyfile` forwards /api/cockpit and /api/command. Runtime cycle runs the cockpit loop (throttled: watches each minute, live truth every 5 minutes,
    the nightly run after the configured hour).
- Tests: `test_signal_truth.py` (23, pure), `test_cockpit.py` (factory, cockpit, statuses and permissions, settings,
  watches, AUTO rules, approval to two COCKPIT orders, reject, the five lenses, attention, drawer, saved views, audit);
  UI `tests/intelligence.cjs` (4) — UI suite 137 PASS; classic roles gain or lose nothing (checked against main).
- Not done / not verified: the second leg's stop is not moved to entry automatically after TP1 (the order engine has no
  amend for a filled order's protective stop) — an alert asks the operator; DXY, yields and India VIX feed the context
  only when collected and named in `context_symbols`; the event calendar is the existing F&O events table; numbers need a
  research run first (nothing is measured on deploy); the live server is not verified until deployed.

## [1.38.1] · 2026-12-11 · Agent: Claude
- **Fix: Access opened only My account** (owner, 11 Dec: "apart from my account nothing is opening"). The side list
  (explorer) sends a go-to-section message; the Access screen first showed while still loading with only My account,
  and `useSection` kept that first list of sections, so it ignored Team, Roles, Approvals and every other section. The
  listener now reads the current sections (`nav.ts`), and Access mounts its shell only after loading (so a linked or
  default section opens too). The UI test now clicks the explorer rows, as a person does (it had clicked the shell's
  own hidden buttons, which is why 1.38.0 passed). MW-86.

## [1.38.0] · 2026-12-10 · Agent: Claude
- **Access & Organisations completed** (owner, 10 Dec: the 118-item gap list "Access & Organisations — full gap list",
  fix every point; MW-86, DEC-190). Every item was built or, where it needs something outside COREI, is stated below.
  - **Navigation (N1–N13):** three groups — Me; This organisation (named); Platform · all organisations (Organisations,
    Logins, Invitations, Platform settings, Isolation tiers, Access log, Permission map). One section at a time
    (StageShell `single`: no tab strip piling up); choosing the current section again returns a detail page to its
    list; a person and an organisation keep their address (`?person=`, `?org=`); one header with a breadcrumb for My
    account, a person and an organisation; Family & delegates only for individuals and families; "Loading…" everywhere;
    the permission map moved to the platform group; Setup › People points to Access (the older screen stays behind a
    button for classic roles and observer accounts).
  - **My account (M1–M12):** two-factor set-up with a **QR code** (`ui/src/qr.ts`, a small encoder — no new package;
    verified by decoding with OpenCV), the apps that work and the steps; recovery codes left, new recovery codes, move to
    a new phone, turn off; profile edit (name, e-mail, phone); **devices** (browser, address, times, sign out one);
    **sign-in history** (good, failed, blocked, with address); sign-in alerts; drop classic roles (owner); a searchable
    permission list; access shared with me (open, decline).
  - **Team and the person page (T1–T21):** edit a person; remove with **delete login**; **lock/unlock**; **reset and
    require two-factor**; reset password (or why not); **make owner / transfer ownership**; nobody removes, suspends or
    locks themselves or the last owner (server-enforced); **CSV import** (all-or-nothing; invitations or temporary
    passwords); **invitations listed, resent, revoked**; **groups** with a role for everyone; roles as rows, owner
    first; account names; filters (role, account, two-factor, sign-in), sort, export; "Active and suspended".
    Person limits now: order value and size, position, open positions, trades a day, total exposure, daily loss
    (USER risk limits), plus **instruments, trading hours (time zone, days) and caps per account / all live / all demo
    in a chosen currency**, checked at placement in the order's governed time (`person_may_place`, FX via `fx_rate`;
    no price or rate → refused, never passed).
  - **Roles, approvals, family, reviews, activity (R, A, F, V, Y, P):** built-in roles adjusted in the organisation's own
    words and reset to default (Owner fixed); holders by name; editor with search and select-all per group; permission
    matrix; Approvals with forgotten-password requests, change requests, history, Approve all and a count in the side
    list; Family by login/e-mail or invitation link, change access, the person can decline; reviews due / next 30 days /
    history and campaigns; Activity filtered by date, person and kind, failed sign-ins shown, paging, CSV of the range.
  - **Organisation settings (S1–S12):** details (legal name, address, contacts, time zone, language, logo, website, tax
    number, type, registration from the jurisdiction's list, currency list); **two-factor at sign-in: off /
    administrators and approvers / everyone** (enforced at sign-in — the old switch only guarded sensitive actions);
    **password policy** (lock-out after N attempts for M minutes, expiry, no reuse of the last N); session length,
    **idle time-out, sessions per person**, new-device alerts; allowed addresses with **your current address and a
    lock-out warning**; invitations listed; **history of changes**; Save all; **close the organisation** (owner).
  - **Platform (O, U, G, I, access log):** organisation edit (name, code, type, jurisdiction, currency), **delete**
    (typed code; memberships end, logins that belong only to it are deleted, records kept; refused with live accounts),
    owner invitations listed, people opened and managed from the platform, **plan catalogue** with trial/end dates and
    billing, **limits on accounts, live accounts, connections and strategies enforced by the database** (trigger
    `corei_zz_org_limit`), feature switches editable, no Enter on archived/deleted, sort and columns, families counted
    apart; **Logins**: lock, unlock, reset password, reset two-factor, sign out, delete, edit, create, filters and flags
    (no organisation, never signed in, locked out); platform settings saved per card with one reason and a **history of
    versions**, jurisdictions with delete, plans, legal links; isolation tiers list every organisation; access log with
    dates and CSV.
  - **Sign-in (L1–L11):** **invitation links** (`/?invite=CODE`) e-mailed when the server has e-mail (otherwise shown to
    copy); sign-up opened by the link asks only for login, name, e-mail and password; **forgotten password** (an e-mailed
    one-hour link, or a request in Approvals — the same answer either way); **one welcome flow** (who set the password
    and why, organisation and roles, new password, two-factor offered or required, where to start); password
    show/confirm/strength/rules; wizard currency list, the short code explained, what team size changes, copy buttons
    and the e-mailed owner invitation; terms and privacy links.
  - **Consistency (X1–X10):** tables stay tables at 756 px (stacking only below 520 px); "Run backup now" (Market data ›
    Archive) and a Problems line that says how; one action row; one word per status; status dots vs outlined kind
    pills; a separate danger zone; dates with their time zone; "No personal limits".
- **Not built (needs something outside COREI — said on the screens):** single sign-on with Google or Microsoft (S12,
  L10) needs an OAuth client registered by the owner; passkeys / security keys (M8, L10) need a WebAuthn verifier;
  payments for plans (O8 records billing; invoices are issued outside). Two-factor at sign-in is **off by default** for
  existing organisations (turning it on forces set-up at the next sign-in, which needs the credential key on the
  server): the owner switches it on under Access › Settings › Security.
- Migration 111 (idempotent, applied twice): login phone, password history and change time, deleted state; session
  address and browser; organisation profile, billing, deleted state; invitation e-mail, name, scope, revoke; forgotten
  password requests; groups (row-level security); the plan-limit trigger.
- Tests: `backend/tests/test_access_complete.py` (7 scenarios end to end); UI `tests/trading.cjs` and
  `tests/configuration.cjs` updated for the new screens and the welcome flow. Not verified: real e-mail delivery (no
  SMTP in CI); the live server at 756 px by eye (the CSS rule and the UI test cover it).

## [1.37.0] · 2026-12-10 · Agent: Claude
- **Strategy lifecycle** (owner, 10 Dec: no way to change a strategy's code, delete a test strategy or archive one,
  MW-85, DEC-189): Archive (reason; hides it from Studio, intelligence cases and the default registry list; frozen),
  Restore (back to the status it had), Delete permanently (admin, re-authentication, type the code; only a strategy that
  was never approved, deployed, signalled or run; leaves a tombstone and keeps every backtest and optimisation row so the
  trial count stays honest), Delete draft version (never approved, unused). Code and name are editable; a code change
  needs a reason and keeps all links (they use the id). A running strategy cannot be archived.
- Migration `110_strategy_lifecycle.sql`: status ARCHIVED, archive columns, `cfg_strategy_tombstones` (insert-only,
  tenant RLS), and a narrow purge exception on `si_case_events` (only for the strategy being deleted, in that transaction).
- API: `GET /api/config/strategies/{id}/lifecycle`, `POST …/archive`, `POST …/restore`, `DELETE /api/config/strategies/{id}`,
  `DELETE /api/config/strategy-versions/{id}`, `GET /api/config/strategy-tombstones`; `GET /api/config/strategies?archived=`.
- **Studio › Build redesigned:** header with name, code, stage, scope badge (Universal / Only: …), ✎ Rename, ⋯ lifecycle
  menu, "n of 7 gates passed"; Build as labelled sections (Universe, Context, Trade plan and sizing, Strategy limits,
  Execution, Test settings) with pickers instead of JSON; signal-blend components and filters as a table; data source
  picker; JSON only under Advanced in Pro view; sticky action bar; one column on narrow windows.
- **Strategies & evidence:** Show active / archived / all, select-and-archive, editable code with reason, lifecycle
  actions in the strategy window, Delete draft.
- Tests: `test_strategy_lifecycle.py` (6) and related strategy/access suites pass; UI suite 133 PASS (two new tests).
- Not verified: on the live server until deployed.
## [1.36.2] · 2026-12-10 · Agent: Claude
- **No working database backup since 1.33.0 (critical)** (owner's check of the live site, DEC-188, MW-84): the nightly
  pg_dump refused the organisation tables (FORCE row-level security: "query would be affected by row-level security
  policy"). The backup now reads through the policy with every organisation visible (`--enable-row-security`,
  `corei.tenant_all=on`). Reproduced on a 1.36 database as the server role; the fixed dump restores with every row count
  equal. Test: a database whose owner is under FORCE RLS, with an organisation context left set, dumps every row.
- **Content is 12 px** (owner: important text was small): measured screen by screen on the live server — table cells,
  list items, labels and paragraphs were 11 px on Home, Market data, Option chain, Strategies, Strategy Studio,
  Portfolio, Post-trade, Execution and Access. They are 12 px now; 11 px stays for column headers, badges, captions and
  meta lines only. Section headings 12 px with 4 px margins (Signals had 10 px gaps above every table).
- **The (i) is quiet and takes no line:** a small muted italic i (no circle, no fill), brighter only on hover. A long
  note folds into the (i) at the end of its section's title (one (i) per title, showing all its notes); it no longer
  keeps a row of its own. Short notes are plain text without an (i) in front. The (i) is drawn by CSS, so titles keep
  their own text.
- **Access › Roles is one compact table** (role, what it does, can, cannot, people) instead of 190 px cards.
- Tests: backup under FORCE RLS; UI: folded note behind its title's (i), roles table; all UI suites, density check.
- Not done: rewording each note (the text is unchanged, now behind the (i)); screens checked on the live server by
  injecting the new styles in a browser only — the full look after deploy still needs the owner's eye.

## [1.36.1] · 2026-12-10 · Agent: Claude
- **Indian instruments showed "There are no stored bars for NSE_INDEX"** (owner's check of the live site after 1.35.3, released as 1.36.1,
  MW-83): Strategy library › Try it on `UPSTOX_AL3696 · NSE_INDEX|Nifty Bank` asked the server for bars of
  `NSE_INDEX`. Screens keep an instrument as one value `<account id>|<broker symbol>` and split it with `split('|')`;
  Upstox symbols carry their own `|`, so the symbol was cut. The workspace chart already split at the first `|`
  (0.95.0); twelve other places did not.
- Fix: one helper `ui/src/source.ts` (`splitSource` splits at the first `|`, an account id never has one) used by the
  Strategy library, Signal library (7 places), Market data, Quick start, Execution workspace, Trading views and the
  extras ticket. Option-desk lines that only shorten a symbol for display are unchanged.
- Tests: `trading.cjs` adds an Upstox source and checks Try it asks for `NSE_INDEX|Nifty Bank` whole — fails on the
  old code (`NSE_INDEX`), passes now; UI suite 131 PASS.
- Not verified: on the live server until deployed. TSMOM has a 252-bar look-back, so with ~240 Nifty Bank H1 bars
  it shows "Not enough bars yet" until more history is collected (expected).

## [1.36.0] · 2026-12-10 · Agent: Claude
- **The owner's two design rules, written and enforced** (DEC-187, MW-82; audit "Density and explanations audit —
  COREI workstation"): rule D (no blank space, readable type, tight spacing) and rule E (explain once) are in AGENTS.md
  with numbers; `scripts/check_density.py` (CI: scripts/tests/test_density.py) fails the build on a breach.
- **Readable type, one scale:** every stylesheet rewritten to an 11 px floor (125 rules were 8–10.5 px; em sizes are
  floored with max(11px, …)); chart labels 11 px. Tokens `--fs-1`…`--fs-4` (11–14 px, follow the UI size setting).
- **Tight spacing:** box paddings and gaps of 12 px or more (141) brought to 8 px, structural indents kept; tokens
  `--sp-1`…`--sp-4`. Counts are one-line stat strips (label and value side by side) instead of tall tiles (Strategies,
  Signals, Risk, Access…); empty states are one line. Floating windows slimmed: 30 px title bar, 26 px controls with a
  16 px close glyph, 8 px padding, 36 px footer (same colour and 13 px type as 1.35.2); Access without cards.
- **Explain once:** a page's explanation opens by itself once, on the first visit, as the (i) popover (nothing on the
  page moves; no "Got it" buttons); then it stays behind the (i). Long notes (10+ words, no button inside) are a single
  (i) everywhere and read in a popover; they no longer expand in place, so buttons keep their place. Field hints became
  the empty field's example (placeholder) and an (i) beside the label. Access purpose lines moved behind an (i).
  Settings › Appearance › Help text: First visit, then (i) (default) · Only behind (i) · Always shown, and
  "Show explanations again". Warnings, errors, blocking reasons, LIVE and stale data are never folded.
- Tests: density check (and its breach detection); UI: first-visit popover once and never again, long note as (i) with
  popover, field hint as placeholder + (i), instrument identity hint behind (i); all UI suites pass.

## [1.35.3] · 2026-12-09 · Agent: Claude
- **Library formulas "Unknown" after a restart** (owner's check of the live site, MW-81): Strategy library › Try it
  answered "Unknown study SUPERTREND" (also TSMOM) on Nifty Bank bars that were collected, while EMA_TREND, DONCHIAN
  and CPR worked. Cause: two background tasks loaded the library at once after a restart; the second read a
  half-filled registry (the check was "not empty", not "finished") and `signal_library.LIBRARY` kept that half copy
  until the next restart.
- Fix: `strategy_lib._ensure()` loads under a lock and marks the registry loaded only after every family module has
  registered; other threads wait. `LIBRARY` is marked full only once loading has finished. No formula, score or
  catalogue entry changed.
- Tests: `test_strategy_library_load.py` (fresh interpreter, family imports slowed, one thread starts loading and
  seven read part-way through: every thread sees all 100) — failed before the fix (a thread saw 31 of 100), passes after.
- Not verified: on the live server until deployed. The "needs …" labels in the library's Data column are fixed
  metadata (options, second symbol…) and do not change with backfill; that is expected.

## [1.35.2] · 2026-12-09 · Agent: Claude
- **Passwords: at least 6 characters** (owner's rule, DEC-186, restating DEC-110): one minimum in Production and
  Development (was 15 and 2), the Access screens (were 8), the server login setup script (was 15) and every
  on-screen text. `COREI_PASSWORD_MIN_LENGTH` can still change it. Existing passwords keep working; a password shorter
  than 6 still signs in and can be changed, and is asked to be changed before a sensitive action.
- **One floating-window standard** (`ui/src/windows.css`, loaded last): detail windows, Access dialogs, password and
  reason confirmations, Execution dialogs, picker windows and floating side panels share one surface and title bar
  per theme, type one step larger than the panels, a 32 px close button (and dock / maximise), and stay inside the
  screen: the body scrolls and the last action row (Save, Confirm, Create) stays visible at the bottom. Access dialogs
  were a different colour (the menu colour): they now use the window standard. Small screens get bottom sheets.
- Tests: platform mode, users, integration gateway, access people (6-character rule); UI suites (texts, Access dialog
  close button).

## [1.35.1] · 2026-12-09 · Agent: Claude
- **Access had no explorer list** (owner's check of the live site, DEC-185, AC-21): the side bar showed the first 12
  links of other screens (Market data, Setup). It now lists the Access sections, grouped Me / Organisation /
  Oversight / Settings & platform, only those the person may open; any screen that publishes sections lists them.
- **Go to anything (Ctrl+K)** finds every Access section (Team, Roles, Approvals, My account, New organisation…);
  developer-only sections appear only for the developer team.
- **My account says who is signed in:** a first card "Developer · Platform owner" (or Firm owner / member,
  Individual) and the organisation being worked in; sign-in & security on the page (two-factor on/off with Set up /
  Manage, password, last sign-in, active sessions, sign out everywhere); classic roles folded away; the permission list
  folded. `/access/me` adds `account` (no secrets) and `membership_id`; anyone may sign themselves out everywhere.
- **The platform owner owns the home organisation** (migration 109): an approved, audited Owner grant and OWNER
  membership for each active home member holding PLATFORM_OWNER; classic roles kept.
- Tests: `test_access_people.py` (me facts, own vs others' sessions, migration 109 twice → one grant, one audit row);
  UI: explorer list, identity card, two-factor row (`trading.cjs`), Ctrl+K Access and developer-only filter
  (`workbench.cjs`); migration 109 run twice as the server role.

## [1.35.0] · 2026-12-09 · Agent: Claude
- **Access & Organisations redesigned, task first** (DEC-184, MW-78, AC-17…AC-20). Every 1.33–1.34 capability kept;
  no browser pop-ups, no raw JSON in the common path, names instead of codes, every audited change asks its reason in
  a dialog that states the effect.
- **Developer: New organisation** (Platform · Organisations): one wizard — Firm / Individual / Family → details (team
  size sets suggested roles and approvals) → owner (invitation code, the default, or a temporary password they must
  change) → plan, people limit, live trading (off by default) → review → the code or login to hand over. Organisation
  page: overview, people, plan & limits, advanced (isolation tier move / rollback), developer entries; Enter with a
  reason dialog; suspend, reactivate, archive, new owner invitation.
- **Team and the person page:** counts (people, waiting approval, reviews due, without two-factor, suspended), search
  and filter; Add person (temporary password or invitation, role cards, all or chosen accounts, optional limits). The
  person page: roles in words with approve / refuse / end, trading limits, security (two-factor, sessions, reset
  password, sign out everywhere), activity; suspend, reinstate, remove (type the login).
- **Person trading limits (enforced):** largest order value and daily loss stop become USER-scope risk limits; live
  yes/no and allowed markets are checked in the order engine before risk (closing a position always passes).
  Migration 108 (`org_memberships.restrictions`, `title`).
- **Roles** as cards (can / cannot / holders, copy into a custom role, grouped permission editor); one **Approvals**
  inbox; **Access reviews** grouped by person with Keep all; **Activity** with CSV export; **Settings** as cards
  (organisation, security, approvals & duties with separation-of-duty rules, sign-up & invitations, developer access);
  **Platform settings** as cards with the raw value under Advanced; jurisdictions edited in a form.
- Endpoints: `/access/overview`, `/access/people/{id}` (+ `limits`, `reset-password`, `end-sessions`),
  `/access/approvals`, `/access/activity`, `/access/platform/organisations`, `/access/platform/tenants/{id}`
  (+ `people`, `owner-invite`). Roles list holders and plain-language text; DIRECT-approval organisations activate a
  new person's role at once.
- Tests: `backend/tests/test_access_people.py`; access, permissions, tiers, order, trading and execution suites; UI
  `ui/tests/trading.cjs` (wizard steps, organisation page, Team, person page, limits, approvals, settings, roles);
  migration 108 replayed as the server role.
- Not built (recorded as gaps): CSV import of people (AC-18), platform-side lock / reset two-factor of a user (AC-19),
  the delegate accepting a family link (AC-20: the holder's act is the consent, as before). Not verified on the live
  server screens until deployed.

## [1.34.1] · 2026-12-09 · Agent: Claude
- **Deploy fix: database update deadlocked with the running app.** Migration 105 changes about 120 tables in one
  transaction; the running COREI services held locks on some of them (seen on the server on pf_positions), and
  PostgreSQL cancelled the update as a deadlock (nothing was changed). The database step now pauses the COREI services
  while migrations are pending (deploy starts them again), waits at most 60 s for any lock, retries a deadlock or lock
  timeout up to 3 times, and starts the services again if the update still fails. Nothing pending: services untouched.
- Tests: `scripts/tests/test_database_setup.py` (pause, retry, restart on failure, nothing pending); migrations
  105–107 replayed as the server role on a 1.32-era database.

## [1.34.0] · 2026-12-09 · Agent: Claude
- **Fixes the failed 1.33.0 deploy.** Migration 105 updated `tenant_id` on insert-only tables (audit, order events,
  decisions…), which refuse updates; the deploy rolled back with no change. 105 now adds the column with a default
  instead (no row updated). The deploy prints the database's own error lines when an update fails.
- **Fine permissions on every endpoint** (DEC-183, MW-77, AC-10). All 724 endpoints map to one permission; duty roles
  are checked against it (trader: orders yes, limits and strategies no; quant: strategies and backtests yes, orders no;
  risk manager: limits and kill switches yes, orders no); the classic four roles keep exactly their reach; new
  **Access › Permission map**; `trading.view` and `risk.case.manage` added.
- **Codes per organisation** (AC-11, migration 106): the same account / connection / strategy / playbook codes in two
  organisations; one firm-wide limit, kill switch and trading state per organisation, applying to its orders only.
- **Isolation tiers** (AC-12, migration 107): move an organisation to its own schema or a dedicated database (pause,
  copy, verify every table, switch, resume; rollback); **Platform › Isolation tiers** shows every move step by step;
  the tier is no longer edited by hand.
- **New venues** (AC-13): Binance (spot, USDⓈ-M futures), Bybit v5, Interactive Brokers (Client Portal Web API) and FIX
  4.2/4.4 order routing, with reconciliation book reads; `docs/PROVIDER_CAPABILITIES.md` regenerated.
- Tests: `test_permissions.py`, `test_tiers.py`, `test_venues.py` (adapter kit and full lifecycles through the order
  engine), the full backend suite, the UI suite (permission map, isolation tiers), a replay of migrations 105–107 on
  a copy of the server path with insert-only rows.
- Not verified: the venues against their real sandboxes; a dedicated instance in operation. Open: AC-14 (per-organisation
  firm currency and risk settings), AC-15 (persistent FIX sessions), AC-16 (tier-aware jobs beyond orders and risk).

## [1.33.0] · 2026-12-09 · Agent: Claude
- **Organisations and access: developer, individual and firm logins** (DEC-182, MW-76, gap section AC). Migration 105.
  - **Organisations** (individual or firm); today's data is the HOME organisation; an organisation switcher in the top
    bar; the new **Access** screen (my access, members & grants, roles, separation of duties, access reviews, family &
    delegates, notices & platform access, invitations, organisation settings, and the platform console).
  - **Isolation:** `tenant_id` on 118 organisation tables, filled from the parent record, guarded by forced PostgreSQL
    row-level security (request organisation set per connection; background jobs unchanged). Market data, instruments,
    providers, reference data, intelligence and option chains stay shared.
  - **Developer login (platform roles):** owner with every access and control in every organisation; engineer,
    operations, support, security, compliance roles; every entry logged with a reason; OPEN / NOTIFY / CONSENT
    transparency, emergency entry, consent requests; platform settings (onboarding, ceilings, catalogue writes, duty
    sets, review period) and editable jurisdiction rule profiles (GLOBAL, IN, US, GB, EU, SG, AE).
  - **Individuals:** sign-up when an onboarding mode allows it (per jurisdiction), own organisation, own brokers and
    accounts (any venue, any number), family view / delegate trader / advisor access to named accounts.
  - **Firms:** 12 duty templates plus the 4 classic roles and custom roles; one person may hold several; grants with
    scope (organisation, account groups, accounts), second-person or direct approval, end dates, 90-day reviews
    (unreviewed grants suspended), separation of duties BLOCK / WARN / COMPENSATE; self-approval SECOND_PERSON /
    COOLING_OFF / PAPER_ONLY / DAILY_REVIEW within platform ceilings, each self-approval recorded.
  - **Decision function** `GET /api/access/decide` (ceiling → membership + two-factor → grant → scope → policy).
  - The classic four roles keep working everywhere (derived from grants in the current organisation); the classic
    user screen, infrastructure, database, feeds, bridges, firm policies and the shared catalogue belong to HOME and
    platform roles.
  - Test clocks: option-chain tests no longer depend on 8 Dec 2026 being in the future (IST market date).
- Tests: `tests/test_access.py` (5 end-to-end scenarios incl. row-level security as a non-superuser), the full backend
  suite, the UI suite (organisation switcher and Access screen).
- Not done (AC-10..13): every existing endpoint still checks the classic roles (not fine permissions); codes are unique
  across organisations; schema/database-per-organisation moves are not automated; crypto and multi-asset broker
  adapters are not built.

## [1.32.0] · 2026-12-08 · Agent: Claude
- **Strategy Studio completion and navigation clean-up** (DEC-181, MW-75). Migration 104. Closes the seven partial
  items of 1.31.0 and the two F&O / timeframe follow-ups. Removed from the Strategies page (capability kept, in the
  Studio, old addresses redirect): Strategy workflow, Strategy case & gates, Robustness, Regime fitness, Capacity,
  Research log, Options structures, Health & decay, Decisions & why, Champion / challenger.
  - **One run service** (SI-5): `studio/runs.py` creates every run (Strategies, Studio, desk, challenger, roll) with its
    origin. **SHADOW runs** beside the RUN: paper, signals-only forever, never ordered (even by hand).
  - **Go-live applies execution and risk** (SI-8): handoff, order type, time in force to the run's policy; risk keys as
    strategy limits through the risk module.
  - **Champion / challenger live** (SI-15): the challenger runs as a shadow; evaluation adds the live signals' result.
  - **Context as rule inputs** (SI-18): event_window, minutes_to_event, minutes_since_event, oc_pcr, oc_atm_iv,
    oc_iv_rank, oc_max_pain_gap_pct, oc_age_min — point-in-time in runtime, backtest, optimise and preview.
  - **Options structures through the order engine** (SI-20): OMS execution (paper or broker account; live behind
    `studio.options_live` and a Risk approver), hedges first, never re-sent; triggers open and close on a run's target.
  - **AI drafting** (SI-24) with the rule reader as fallback; `describe` takes `use_ai`.
  - **F&O contract rolls** (SI-31): automatic for a flat paper run; a proposal otherwise; `POST /api/studio/deployments/{id}/roll`.
  - **Timeframe fit** (SI-32): refused at create; an existing misfit run holds entries visibly instead of stopping.
  - **Navigation** (SI-7): Strategies is the book; the Studio has one stepper with status, "All tools" as a menu, and
    the same sub-tabs per stage (Prove: Funnel / Robustness / Regime / Capacity / Research log / Jobs; Go live: Gates /
    Case & compliance / Runs / Start a run / Options; Watch: Health / Why / Challenger). Build shows the layer forms for
    every algorithm, a parameter editor for non-Rules algorithms, and an execution form.
- Tests: `tests/test_studio_completion.py` (8), studio and intelligence suites, full backend suite, UI suite.
- Not verified: live option legs against a broker (order-engine answers simulated in tests); a WORKING leg is resolved by
  a person, not polled; the live server. Next: verify on the server after the update.

## [1.31.0] · 2026-12-08 · Agent: Claude
- **Strategy Studio re-architecture and one strategy flow** (DEC-180, MW-74), built from the design "COREI Strategy
  Studio & one strategy flow — design" with the owner's proposed defaults. Migration 103. Package `studio/`, API
  `/api/studio` (routed in `deploy/workstation.Caddyfile`). Nothing removed: the workflow builder, the signal scanner,
  every Strategies section and every older route keep working.
  - **One definition per version** (schema 2): universe (with an F&O contract rule), timeframes and higher-timeframe
    confirmation, context (regimes, volatility, live regime check), logic, trade plan, sizing, risk, execution and test
    settings. The version's algorithm and parameters are composed from it, so the Studio, the backtest, the gates and
    the runtime use the same logic and the same fingerprint. Every save is a revision; approved versions stay frozen;
    "next version" copies the definition.
  - **Studio flow**: seven stages (Ideas, Build, Test, Prove, Go live, Watch, Review) under a fixed header (strategy,
    version, case stage, gates G0–G6, logic fingerprint, tested-logic badge, Simple / Pro, next step). Ideas: create from
    a few answers, from a sentence (deterministic reading: what was understood and what was assumed) or a copy.
    Build: Rules rows, guided summary, Graph (rules convert to a calculation-graph draft), Code (JSON), Options.
  - **Higher-timeframe confirmation** in every algorithm (point-in-time: a higher bar counts only once closed) and a new
    **ENSEMBLE** algorithm over approved versions (vote or weighted, threshold).
  - **One research record** (`studio_research_jobs`): backtest, other markets and timeframes, robustness, regime,
    capacity, optimise, walk-forward and the **robustness funnel** (ordered checks that stop at the first failure);
    older runs are indexed; failed runs count as trials; G3 shows the trial count. **G2 checks that the backtest ran
    the current logic** (an edit after the backtest is untested).
  - **Preview with every condition's value** per closed bar and the nearest miss; live decision traces now hold the
    pipeline steps and the rule's condition values on the decision bar.
  - **One run service**: Go live creates paper, shadow, pilot or live runs from the definition's sizing and plan
    through the strategy registry (activation by a Risk approver behind the gates). **Decision pipeline per run**:
    timeframe confirmation, selection policy, desk decision and regime check ON / ADVISORY / OFF (logic and risk always
    ON; an empty pipeline behaves as before). **Overrides** (size, pause, note) expire by themselves; a paused run is
    never resumed automatically; a real-money size increase by override is refused. Desks are shown as groups of runs.
  - **Options structures on paper**: open, adjust (shift, close a leg, add a leg) and close; hedges are filled before
    shorts; an UNKNOWN leg halts the structure and is never re-sent (a Risk approver resolves it); Greeks limits (delta,
    vega, theta) and max loss checked before opening and on every adjustment.
  - **Monitor**: overrides expire; LIVE cases are re-tested automatically every 30 days (a failure proposes moving the
    case back); recalibration proposals from live slippage; retirement proposals on regime extinction and lasting
    shortfall; running challengers re-evaluated weekly; strategy portfolio shows each run's marginal volatility.
- Partial (GAP_REGISTER section SI): SI-5 (desks still create runs through their own controller), SI-7 (older duplicate
  screens kept and linked), SI-8 (risk and execution layers stored, not yet applied at go-live), SI-15 (challengers
  are replays; a shadow run of another version on the same instrument, account and timeframe is blocked by the
  one-run rule), SI-18 (event window and option-chain score are not rule inputs), SI-20 (structures on paper with model
  fills; no live legs, no automatic entry trigger), SI-24 (the sentence reader is deterministic; AI drafting not built).
  The F&O contract rule is resolved read-only; rolling is a person's new run. Not verified on the live server.

## [1.30.0] · 2026-12-08 · Agent: Claude
- **Strategy intelligence** (DEC-179, MW-73). Built from the design "COREI Strategy Intelligence — end-to-end design"
  with the owner's proposed defaults. Nothing removed: every Strategies section, the Strategy Studio and the
  deployment lifecycle work as before. Migration 102 (`si_*` tables). Package `stratintel/`, API `/api/strategy-intel`.
  - **Strategy case** (SI-1, SI-22): one case per strategy, opened at the stage its records show (IDEA → DRAFT →
    RESEARCH → VALIDATED → PAPER → PILOT → LIVE, plus PAUSED and RETIRED). It holds the hypothesis, expected regime,
    failure condition, owner, mode (retail / professional / institutional), SEBI algo type and algo ID, allowed regimes
    and an insert-only history.
  - **Gates G0–G6** (SI-6, SI-11, SI-26): one engine, measured checks with the value and the mode's threshold; a missing
    measure fails and says what to run. Forward moves need every gate passed over or an unexpired waiver (professional
    and institutional only, at most 30 days, never G6). LIVE needs a Risk approver; institutional mode adds four-eyes
    against whoever moved it to PILOT. G5 checks white/black box, algo ID and logic hash for Upstox real-money runs.
    Real-money activation needs the case at PILOT or LIVE: enforced in institutional mode by default, a recorded
    warning elsewhere (`enforce_live_gates`).
  - **Five-layer definition** per version (SI-8): universe, signal, sizing, risk, execution, with a logic hash.
  - **Research** (SI-12, SI-9, SI-13, SI-21): robustness score 0–100 (trade-order Monte Carlo, price noise, doubled
    costs, ±20% parameters, walk-forward efficiency, PBO, deflated Sharpe, minimum backtest length), seeded and replayed
    in memory; regime fitness (trend × volatility, session, event window) with proposed allowed regimes; capacity
    (slippage by size, order-book walk, break-even cost); research log of every run; leaderboard with admission tests.
  - **Live** (SI-10, SI-17, SI-28, SI-25, SI-30): a strategy monitor (lease `strategy-monitor`, every 60 s,
    `COREI_STRATEGY=off` disables it) measures each running deployment: health 0–100 (data, signals, refusals,
    slippage, decay), edge decay by CUSUM against the evidence backtest, live vs backtest shortfall. On decay: retail
    pauses, professional notifies, institutional opens a risk case. Re-validation and retirement are proposed in the
    case history; a person decides.
  - **Decisions and context** (SI-16, SI-18, SI-9): every signal decision is traced with its stage, reasons and inputs;
    "why" with the nearest miss; market context (regime, session, spread, data age, depth, option chain). The live
    regime check runs before sizing for new positions: REFUSE in professional and institutional, a warning in retail.
  - **Strategy portfolio and champion/challenger** (SI-14, SI-15): daily P&L correlation, diversification ratio,
    allocation proposals (equal, equal risk, risk parity, Kelly-capped, owner) with a cap per strategy; approval sets
    deployment weights; raising real money needs an approver other than the proposer. A challenger version is replayed
    on the champion's data and compared; promotion stays the owner's.
  - **Options structures** (SI-20): 13 structures and custom legs: Black-76 prices, payoff, breakevens, max profit and
    loss, SPAN-style margin (the scan is now shared with `riskintel/span.py`). Preview only.
  - **Assistant** (SI-24): a deterministic reading of the case; the AI analyst answers too when configured and the mode
    allows (on for retail and professional). It drafts only.
  - **UI**: 13 new Strategies sections (cockpit with Simple / Pro columns, case & gates, robustness, regime, capacity,
    research log, leaderboard, options structures, health & decay, decisions & why, champion / challenger, strategy
    portfolio, settings).
- Not done or partial: see GAP_REGISTER section SI (SI-2, 3, 4, 5, 7, 19, 23, 27 open or partial; options structures
  are not executed live; the challenger is a replay, not a parallel live run). Not verified on the live server.
- Next: owner review of thresholds per mode; deploy; load real SPAN parameters before using margin figures.

## [1.29.0] · 2026-12-08 · Agent: Claude
- **Risk intelligence, part 2** (DEC-178, MW-72). Six items that were open after 1.28.0 are now built, and a bug found
  on the live server is fixed. Nothing removed. Migration 101.
  - **India F&O margin, SPAN-style** (RI-09). For each underlying:
    - the whole position is revalued under the 16 standard scenarios (price moves of ±1/3, 2/3 and 3/3 of the scan
      range, volatility up and down, and two extreme moves counted at 35%);
    - the largest loss, floored by the short-option minimum, plus exposure margin, is the margin;
    - prices use Black-76 in Decimal on the forward and ATM volatility of the latest option-chain read.

    Parameters are set per underlying and versioned. The seeded values are labelled ILLUSTRATIVE until the owner loads
    the exchange's SPAN file. New screen: Risk › SPAN margin. New limit: MAX_SPAN_MARGIN_PCT. The setting
    `india_span.gate` makes the order check use SPAN instead of notional ÷ leverage (off by default). What-if shows F&O
    margin before and after.
  - **Monte Carlo VaR** (RI-07). Correlated paths are drawn from the sample covariance (Cholesky), with a normal or
    Student-t distribution. Runs are seeded, so the same inputs give the same figure. VaR and ES are shown beside the
    historical figures.
  - **Order-book depth** (RI-18). The Upstox reader now keeps every book level (5 on REST and the V3 stream). The
    collector stores the latest book per symbol in `md_depth`; other sources can post it to
    `POST /api/trading/risk/depth`. Two new limits:
    - MAX_DEPTH_SHARE_PCT: the order's share of the visible book on the other side;
    - MAX_EXIT_MINUTES: minutes to exit at a set participation in recent one-minute volume.

    Missing or stale depth refuses (a warn-only limit warns instead). Brokers & liquidity shows the book, the exit walk
    (share, average price, slippage) and the time to exit for every holding.
  - **Live utilisation of desk, strategy, run, instrument, broker and user limits** (RI-17). The monitor measures each
    one the way the order check does and shows the account closest to the limit. Warnings, breaches and playbooks fire
    on those scopes too.
  - **Correlation-aware sizing** (RI-06):
    - The pieces: an EWMA correlation matrix (Decimal), a diversification ratio and Risk › Correlation.
    - What it does: with `correlation_sizing.on`, a new strategy position that doubles up on what is held is cut by
      1 − strength × weighted correlation (with a floor). A hedge is never enlarged.
  - **Custom risk graphs enforced** (RI-08 / G-13). An approved RISK_CHECK graph can be bound to the firm, an account,
    a run, a desk, a strategy or an instrument, and now runs in the order check for new risk.
    - ENFORCE refuses; ADVISORY warns.
    - A graph that cannot run refuses by default (setting `risk_graphs.on_error`).
    - Bindings made before this release were set to ADVISORY, so nothing started refusing on its own.
    - The graph workbench has a "Put to use" control for risk checks.
- **Fix (seen live on 1.28.0):** about 15% of monitor runs failed with "integer out of range". A limit approached at a
  crawl gave a time to breach too large for the column. Projections beyond a week now read "not on this pace".
- **Adaptive limits are tested:** volatility ×2 halves the limit; a calm market never loosens it.
- **UI test:** the option-ribbon check no longer depends on today's date (it failed on 2026-12-08 on main too).
- Tests: `test_risk_intelligence_2` (10 tests). Upstox reader and stream decoder tests updated for the book. Full backend
  and UI suites pass.
- Verified on the live site (1.28.0): Risk cockpit and Monitor health are present; workspace tabs have a close button;
  the option chain has the weekly / monthly / rolling expiry chooser in the bar and the panel.
- Not verified: the depth feed and SPAN figures on the owner's server (they need live Upstox data and an option-chain
  read). The SPAN figures are not the exchange's until its parameters are loaded; the broker's margin is binding.
  Collector depth storage is covered through the API path, not with a live reader.

## [1.28.0] · 2026-12-07 · Agent: Claude
- **Risk intelligence, end to end** (DEC-177, MW-71). Risk was a yes/no gate at order time plus reports; it now watches
  continuously, warns before a limit, responds in graded steps, explains itself, tests its own models and keeps a case
  for every incident. Nothing removed: every earlier Risk section, limit, kill switch and check is kept. Migration 100.
  - **Graded trading states** per firm, account, strategy, instrument, run, desk, broker or user: CAUTION (new risk at a
    cut size), REDUCING (only orders that shrink a position), HALTED (no new orders; flatten still works), FLATTEN (the
    monitor closes, then HALTED). The tightest covering state applies at the gate; kill switches read as HALTED.
  - **Limits:** 11 new kinds (open positions, trades per day, losing streak, cool-down, concentration %, exposure per
    broker, spread %, expected shortfall %, risk per trade to the stop, longest holding, worst stress loss %); three new
    scopes (desk, broker, user); per limit a warning ladder, warn-only, adaptive tightening with volatility (never
    loosens), start/end times, manual vs strategy orders. An older screen editing only a value keeps those options.
  - **Continuous monitor** (every 5 s, one holder by lease; in the API or the optional `corei-os-mini-risk` service):
    utilisation with projection to breach, warning events, operational signals (UNKNOWN orders, reconciliation breaks,
    frozen feeds → owner-set state, released when they clear), behaviour guard (on in Retail), square-off times,
    longest holding, FLATTEN execution, time-based releases, overdue approvals, daily report. If the monitor falls
    behind, new risk is refused (owner default REDUCING; setting).
  - **Playbooks** (8 built in, editable): notify → size cut → reduce only → cancel risk-adding orders → halt → flatten →
    open a case; once per trigger; steps needing approval wait in Approvals (Institutional approval-led; flatten always
    approved by a person by default). Cancels and flattens go through the order engine; UNKNOWN orders are never touched.
  - **What-if** through the real gate inside a rolled-back savepoint (several trades and limit changes: verdicts with
    explanations, VaR/ES, gross, concentration, every stress scenario before and after).
  - **Explain** every refusal in plain words with the fix; **cases** (owner, cause, lesson required to close);
    **profiles** (Retail/Professional/Institutional presets, versioned, preview then apply); **budgets** (firm → child
    trees, never above the parent, applied as limits).
  - **Models:** parametric vs historical VaR, VaR backtest (Kupiec, Basel light), stressed VaR, reverse stress, gap risk,
    each run stored with an inputs hash; 6 illustrative scenarios added (labelled illustrative, not recorded history).
  - **Analytics:** concentration (HHI, effective N), exposure per broker, liquidity (spread vs normal, slippage),
    attribution per strategy, cockpit, daily and on-demand reports.
  - **Risk page:** 18 new sections (cockpit first) beside the 13 existing ones; alert channels can subscribe to RISK.
- **My workspaces:** each workspace tab has a close button (×). Closing hides the tab in this browser only; the
  workspace keeps running and reopens from All workspaces.
- **Option chain page:** the expiry chooser of the workspace chain — weekly and monthly groups with days left, rolling
  rules (nearest, current/next week, current/next month, ≥ 7 days), previous/next — in the page bar and in the chain panel.
- Tests: test_risk_intelligence (states at the gate, new kinds, warn-only, cool-down, risk per trade, monitor → breach →
  playbook → approval → flatten → case, idempotence, stale monitor, what-if = gate and keeps nothing, profile, budgets,
  settings validation, Kupiec/stressed VaR maths); UI suite.
- Not built / partial (honest): India SPAN margin (an option, not modelled); Monte Carlo VaR; order-book depth for
  liquidity; utilisation is measured per account (desk and strategy limits are enforced at the gate but not yet shown
  as live utilisation); custom risk graphs stay advisory; firm reporting currency still the owner's choice.
- Owner: after the update open Risk › Risk cockpit and Risk › Monitor health (status OK within a minute); choose the risk
  mode in Risk › Risk settings (Professional by default); subscribe an alert channel to RISK in Setup › Alerts.

## [1.27.0] · 2026-12-07 · Agent: Claude
- **Owner decisions recorded and the verification build** (DEC-176, MW-70). Soft freeze until the first DEMO trade
  (CR-01); definition of done and starting choices as recommended, all adjustable (CR-07); exact-price option A (CR-12);
  every Indian account-scope option kept (CR-23). Migrations 097–099.
  - **E2E drills on Paper (CR-19, 097):** partial fill (half filled, rest cancelled, closed, book reconciled), unknown
    outcome (never re-sent, blind cancel refused, duplicate intent refused, audited resolution), restart (working order
    and trail read back, replayed intent refused). Refused on DEMO/LIVE before anything is sent.
  - **Timeframe override vs copy (CR-16):** advisory, glossary, a link to copy from the deployment form, and the profile
    option `require_timeframe_evidence` (INSTITUTIONAL); one activation rule for both doors (desk starts now also honour
    the explicit-size rule of 1.26.0).
  - **COREI asks CORE-AI (CR-35, IG-G1, 098):** Setup › Integrations › Ask CORE-AI; signed request/response, secrets
    removed, every call recorded; advice only.
  - **Broker session hours (G-MD-04, 099):** COREI_Push EA 1.02 sends each symbol's trading sessions; "Use the broker's
    hours (MT5)" on the instrument applies them.
  - **Code health:** workspace_plan.py and venue_setup.py split out (CR-30); every backend file states what it must
    never do and release_check enforces it (CR-29); older gap-register rows re-verified (CR-20).
- Tests: drills in test_execution; override rule in test_governance; outbound ask and stored broker sessions in
  test_intel_service; broker hours in test_backup_feed; header rule in scripts tests.
- Owner: update the EA on each terminal to COREI_Push 1.02 for broker sessions (older EAs keep working without them).
- Not verified here: a real CORE-AI answering ask.request; EA 1.02 compiled in MetaEditor (written to the MQL5 API,
  not compiled in this sandbox); the order error the owner sees (not yet reproduced).

## [1.26.0] · 2026-12-07 · Agent: Claude
- **Complete the options without narrowing them** (DEC-175, MW-69). Owner-approved CR-11, CR-12, CR-15, CR-23 and
  simplifications P-A, P-C, P-D, P-E, P-F, P-G, plus CR-10, 17, 19, 21, 22, 25, 30–32, 34–39, 42. Nothing removed; each
  new choice sits beside the old behaviour, which stays available (mostly as the default). Migrations 090–096.
  - **Money and sizing.** Capital changes are dated events (CR-10, 090). Size records whether it was chosen
    (CR-15, 091); the INSTITUTIONAL profile refuses activation on the default size, others advise.
  - **Research.** Scan by version (CR-17); Compare explains why runs differ (CR-32); blends pin their definitions (CR-31).
  - **Operations.** E2E scenarios FLOW (with lineage, book check) and RISK_REFUSAL (CR-19, 092); exchange holidays and
    per-instrument hours (CR-21, 096); backup price feed per deployment (CR-22, 093); readiness from every source in
    one list `GET /api/trading/readiness` (P-A).
  - **Accounts.** Indian account scope policy with FAMILY relationship (CR-23, 094).
  - **Data.** Exact NUMERIC price views `md_latest_exact`, `md_bars_exact`, `md_exact()` (CR-12, 095).
  - **Database console (CR-11, P-F).** Structure changes become a checked migration file in Production (choice:
    automatic, apply now, migration file); spreadsheet and editor are one console.
  - **Words and screens.** Glossary (P-D, CR-27, CR-42); one home per record (P-C); layout follows the account and role
    layouts (P-E, CR-38); ticket drafts survive a refresh (CR-36); "Loading…" never shown as empty (CR-39).
  - **Catalogues.** One formula catalogue with graph ids (CR-25); options regimes map to general regimes and option
    fills take brokerage from the account schedule (CR-37).
  - **Scale.** Optional `corei-os-mini-intel` service with a single-engine lease (CR-34); gateway SSE quote stream and
    backtests (CR-35); strategy configuration split from Configuration.tsx (CR-30, partial); `docs/README.md` map (P-G).
- Tests: new `test_account_scope.py`, `test_intel_service.py`; added cases in test_db_admin, test_execution (exact
  prices, readiness engine, capital events, E2E refusal), test_backup_feed (instrument hours), test_calc (catalogue),
  test_options_intel (regime map), test_integration_gateway (stream, backtests). UI tests updated for the Glossary
  category and the E2E scenario field.
- Not verified here: the separate intelligence service under systemd on the owner host; SSE through Caddy on the live
  site; the Indian account scope against the firm's actual registrations (owner/compliance).
- Next: convert stored price columns if chosen (CR-12 option); E2E partial-fill/UNKNOWN/restart scenarios (CR-19);
  broker-read session hours (G-MD-04); split workspace_control.py and config_store.py (CR-30).

## [1.25.0] · 2026-12-07 · Agent: Claude
- **Evidence spine and honest guidance**, from the whole-project counselling of 7 Dec. No feature, provider, mode or
  setting was removed. Rows CR-n are in `docs/GAP_REGISTER.md` (current-status table at the top).
  - **UTC database sessions (CR-41).**
    - Every connection now runs in UTC, whatever the server's time zone.
    - Why: with PostgreSQL in Asia/Kolkata, as on an Indian host, 13 tests failed, among them the outage backfill
      storing no broker bars.
    - CI now runs the whole suite with the database in Asia/Kolkata.
  - **Evidence says what it covers (CR-03).**
    - Strategies › Evidence shows the instrument, symbol and timeframe of the evidence run, and how many runs of these
      parameters exist (and how many were net positive). The approval records the same.
    - New check: deflated Sharpe ratio (PROFESSIONAL 0.50, INSTITUTIONAL 0.90; RETAIL off).
  - **LIVE evidence per instrument and timeframe on desks and setup gates (CR-04)**, as activating a deployment already did.
  - **Deployments keep their evidence run (CR-06, migration 089).**
    - "Propose Paper deployment" carries the evidence run. Each backtest row in the strategy workflow has "From this run".
    - Without a chosen run, COREI links the newest run of the version on that instrument and timeframe. Existing
      deployments were linked by the migration where such a run exists.
    - The deployment window shows the run and any difference: no run, another instrument, timeframe or parameters.
    - Drift compares live results with this run.
  - **Operate path (CR-05).**
    - Gates passed by override are marked "overridden" in amber.
    - New step "The strategy traded by itself": tickets and the end-to-end check do not count.
    - Paper "reconciled" now checks every paper position against its fills.
  - **Manual signals and the end-to-end check** are stamped with the deployment's last closed bar (CR-18).
  - **PROFESSIONAL re-checks the DEMO risk minimum at every dispatch (CR-14).**
  - **Risk graphs are labelled advisory (CR-13):** the built-in limits are the checks that block.
  - **Compare up to six backtests** on the screen (CR-40). The release check notes files without a header "Must never" line.
- Migration 089. DEC-174, MW-68.
- Verified: the full backend suite against a PostgreSQL database in Asia/Kolkata, the UI tests and the scripts tests.
  New tests cover:
  - the time zone;
  - evidence scope and the deflated Sharpe check;
  - the deployment evidence link (chosen, kept, re-matched, a run of another version refused);
  - the desk's LIVE evidence check per instrument and timeframe;
  - the Operate path (strategy order, paper book break).
- Not verified: the owner's server after the update (run the update, then Setup › Operate path), any broker account.
- Next, needing the owner (CR rows):
  - release freeze until Gate E (CR-01);
  - the four set-up decisions (CR-07);
  - one MT5 DEMO route (CR-08);
  - off-site backup (CR-09);
  - the database console in Production (CR-11);
  - exact price storage (CR-12);
  - size required at proposal (CR-15);
  - Indian multi-account scope (CR-23).
- Next, buildable:
  - capital and anchors as dated events (CR-10);
  - "scan this version" (CR-17);
  - more end-to-end scenarios (CR-19);
  - session hours and NSE holidays (CR-21);
  - data failover per deployment (CR-22);
  - the simplification proposals P-A … P-G once approved (CR-26 … CR-28).

## [1.24.1] · 2026-12-07 · Agent: Claude
- Fixes found in the site test:
  - **False 99% drawdown.**
    - What went wrong: after a paper account's starting capital was lowered (100,000 → 1,000), COREI still compared
      with the old 100,000 equity. It reported a 98.99% loss and stopped 7 strategies.
    - Drawdown now counts from the last capital change.
    - The 7 stops stay on until you release them (Risk › Kill switches).
  - **Market data feed now shown.** Market data › the Upstox source › Details shows whether it streams or polls.
- Migration 088. DEC-173, MW-67.

## [1.24.0] · 2026-12-06 · Agent: Claude
- **End-to-end check** (Setup › Operate path).
  - Pick an active deployment and press "Run the check". COREI then goes through the whole flow the way a strategy
    does: price → buy signal → risk → order → fill → position → close → flat → reconciled. You see each step and its
    time as it happens.
  - A pass is saved as evidence and completes the operate path.
  - It runs on paper, or on DEMO after you type DEMO and confirm your password. It never runs on LIVE.
  - Before sending anything, it stops if the market is closed, the price is stale, or the deployment already holds a
    position.
- Migration 087. DEC-172, MW-66.
- Next: Gate E, your final testing.

## [1.23.0] · 2026-12-06 · Agent: Claude
- Usability, part 2 (UX-04): **one guided path from set-up to a trade.**
  - Setup › **Operate path** lists every step in order, for Paper, DEMO or LIVE:
    - choose the mode;
    - the eight set-up steps;
    - deploy a strategy, see it run;
    - first order, first fill;
    - reconciled.
  - Each step is checked from your real data and opens the screen where it is done.
  - The top bar always shows **Next: …**. Click it to go straight there.
  - Nothing else moved: advanced screens are where they were.
- DEC-171, MW-65. No migration.
- Next: the end-to-end flow run (set-up → data → strategy → order → fill → reconcile as one checked run), then Gate E.

## [1.22.0] · 2026-12-06 · Agent: Claude
- Usability, part 1 (UX-01, UX-02, UX-03, UX-05):
  - **First run.** A new installation asks once whether it runs as Development (build and test) or Production (real
    trading), instead of quietly using Production rules.
  - **Passwords.** "Change your password…" now says why: the mode, the minimum, and how to fix it.
  - **Fewer interruptions.** In Development, a password confirmation lasts 60 minutes, or can be switched off.
    Production still asks after 5 minutes.
  - **Bridge set-up.** In Setup › Bridge nodes:
    - the tunnel address is set and tested;
    - a laptop or PC is guided to Tunnel;
    - installing a second bridge on the same machine takes over the first one's accounts, instead of silently
      breaking them.
- Migration 086. DEC-170, MW-64.
- Next: 1.23.0, one guided path from set-up to a running strategy (UX-04).

## [1.21.0] · 2026-12-06 · Agent: Claude
- Phase 5b of the solution blueprint: **Upstox order updates pushed live** (S-1.2).
  - After today's login, Upstox tells COREI the moment an order changes. COREI then looks that order up at once, so
    fills and rejections appear in about a second instead of up to 15 seconds.
  - The pushed message never changes an order by itself: COREI's own look-up does, so each fill is booked once.
  - Orders placed at Upstox by hand, and position changes, trigger a reconciliation of the account.
  - Setup › Servers › the Upstox server › **Order updates**: pushed (default) or look-ups every 15 s only.
  - Execution › Broker connections shows each account's stream.
- DEC-169, MW-63. No migration.
- Phase 5 broker work continues later (another Indian broker, Binance testnet, IBKR, cTrader, FIX orders). Next: the
  workstation usability work (UX-01 to UX-05), then the end-to-end flow and Gate E.

## [1.20.0] · 2026-12-06 · Agent: Claude
- Phase 5a of the solution blueprint: **Upstox V3 live stream** (S-1.2).
  - Upstox prices now arrive as they happen (last trade, best bid/ask, volume) instead of once a second.
  - COREI checks the stream against a REST snapshot first. It goes back to polling by itself if the two disagree or
    the stream fails, so the desk is never left without prices.
  - Setup › Servers › the Upstox server › **Market data feed**: stream (default) or polling only.
  - Market data › the source › Details shows which feed is in use.
  - No new software packages on the server.
- DEC-168, MW-62. No migration.
- Next: Phase 5b, the Upstox portfolio stream (order and position updates pushed to the order book).

## [1.19.1] · 2026-12-06 · Agent: Claude
- **Saved passwords and broker logins work again.**
  - Since 5 Dec, the server could not open its credential key. The bridge-tunnel script locked the settings folder.
    This broke every bridge route, the Upstox login ("Internal Server Error") and showed "Credential encryption is not
    set up".
  - The update repairs the folder, and the script no longer locks it.
  - A key problem now says why and how to fix it, and the health check reports it.
- **Bridge nodes.**
  - A Cloudflare address is refused as a node's host (`my-laptop` had one, so it could never be reached).
  - A node can switch between Direct and Tunnel without being deleted: Edit › How COREI reaches it. It gives a new
    code for the installer, and its accounts keep it.
- **Accounts.**
  - Each bridge route in Connection routes has a node picker to switch the machine in place.
  - Nodes that do not answer are labelled on their "Use bridge" button.
- DEC-167, MW-61. No migration.

## [1.19.0] · 2026-12-06 · Agent: Claude
- Phase 4c-3 of the solution blueprint: **one strategy on several timeframes** (S-4.6, WS-10).
  - In Strategies › Deployments, a deployment can run its version on another timeframe (for example H1 and M5 on the
    same account and instrument). Each timeframe has its own signals, position and record; account and instrument
    limits are shared.
  - The list shows each deployment's timeframe. Changing it on a running deployment needs a pause and a reason.
  - LIVE needs evidence (backtest and paper) on that timeframe. Backtests can now run a version on another timeframe.
- Migration 085. DEC-166, MW-60.
- Phase 4 is complete. Next: Phase 5 (new venues and adapters, workstation usability).

## [1.18.0] · 2026-12-06 · Agent: Claude
- Phase 4c-2 of the solution blueprint (validation and history).
  - **Intelligence validation (S-4.8).** In Strategies › Validation: a signal (or the options intelligence) is
    tested on data it never saw, with labels that only look forward from each event and a purged walk-forward. The
    results are stored. Stages: shadow → advisory → gating, raised only as far as the evidence supports. A LIVE
    signal-blend strategy needs its signals at gating.
  - **History imports (S-4.7).** In Market data › Backfill › Import history from a file: vendor bars come in with
    their vendor, licence and file fingerprint. They fill gaps only and never overwrite collected or broker bars.
- Migration 084. DEC-165, MW-59.
- Next: 1.19.0 (one strategy on several timeframes), the last part of Phase 4.

## [1.17.0] · 2026-12-06 · Agent: Claude
- Phase 4c-1 of the solution blueprint (risk across accounts and options).
  - **Exposure by risk factor (S-5.2).** Across every account in the firm currency, by currency, asset class,
    underlying and sector, with an EWMA correlation of what is held. Firm limits on one factor's net or gross are
    checked before each order.
  - **Options risk (S-5.3).** Per underlying: delta, gamma, vega and theta, and a spot × volatility grid. Limits on
    an underlying's delta, gamma and vega are checked before each order.
  - Screens: Risk › Factors & correlation, Risk › Options risk, Risk › Limits › Factor and option limits.
- Migration 083. DEC-164, MW-58. Gaps: R5.
- Next: 1.18.0 (intelligence validation, point-in-time history), then 1.19.0 (multi-timeframe deployments).

## [1.16.0] · 2026-12-06 · Agent: Claude
- Phase 4b of the solution blueprint (learning spine: promotion and live supervision).
  - **LIVE pilot (S-4.3).** Per deployment: the largest order, and a loss cap that pauses (demotes) the strategy.
    Set in Strategies › Drift › Pilot…, with a reason.
  - **Drift (S-4.4).** A sequential test (CUSUM) of each trade against the backtest. New setting: drift action,
    either alert only (the default) or pause the strategy, which a person then resumes. Paused strategies stay
    visible in Drift.
  - **Sizing graphs (S-4.5, C-06).** An approved sizing graph bound to a deployment or strategy now decides the
    order size; if it cannot run, the order is refused.
- Migration 082. DEC-163, MW-57. Gaps: C-02, C-06, S7.
- Next: Phase 4c (multi-timeframe deployments, intelligence validation, point-in-time history, exposure across
  accounts).

## [1.15.0] · 2026-12-06 · Agent: Claude
- Phase 4a of the solution blueprint (learning spine: research realism and overfitting control).
  - **Backtest realism (S-4.1).** Optional, in the backtest and the optimiser:
    - the spread recorded on each bar;
    - latency in bars;
    - slippage, fixed or calibrated from our own fills;
    - a cap on an entry's share of the bar's volume.
  - **Registry (S-4.2).** Every run records the exact data used (fingerprint), the release, and how many tries came
    before it. It shows the confidence that the Sharpe ratio is real, before and after accounting for the tries.
  - **Optimisations** show the probability that the winner is a lucky pick (PBO).
  - **Compare** up to 6 runs side by side, with a 95 % range of the mean trade.
- Migration 081. DEC-162, MW-56. Gaps: S3, S5.
- Next: Phase 4b (promotion ladder, drift auto-pause, sizing, multi-timeframe deployments).

## [1.14.2] · 2026-12-06 · Agent: Claude
- Serious fix: point-in-time recovery was set up on the wrong PostgreSQL cluster (port 5432) instead of COREI's
  (5433). The script now finds COREI's cluster, and changes and restarts only that one. It undoes the change on the
  other cluster, moving the files it made aside rather than deleting them. `setup-operations.sh` runs this step
  for you.
- Fix: the restore drill could not read the backup file ("Permission denied").
- The backup key is no longer printed by the set-up script.
- DEC-161, MW-55.

## [1.14.1] · 2026-12-06 · Agent: Claude
- Operations set-up in one command: `sudo bash scripts/setup-operations.sh`. It sets the backup key, dead-man URL
  and off-site copy, runs a backup and a restore drill, and prints one status table. Safe to run again.
- Fix: the restore drill refused (and would have used the wrong cluster) when COREI's database is on port 5433.
- Fix: `backup-crypt.py` and `load-test.py` work when started with the system `python3`.
- DEC-160, MW-54.

## [1.14.0] · 2026-12-06 · Agent: Claude
- Phase 3c of the solution blueprint (operations). The runbook is `docs/BACKUP_RESTORE.md`.
  - **Off-site backups (S-8.1).** The nightly dump is encrypted with a separate backup key and sent off-site by any
    command you choose (`COREI_OFFSITE_COMMAND`: rclone, scp, aws). A wrong key, tampering or truncation is refused
    on restore.
  - **Restore drills.** Recorded with backup age (RPO) and restore time (RTO); Health warns when one is due (35 days).
  - **Point-in-time recovery.** `scripts/enable-wal-archiving.sh`; Health shows whether archiving works.
  - **Monitoring (S-8.4).** External dead-man ping (`COREI_DEADMAN_URL`). A CRITICAL alert that could not be
    delivered is escalated to every channel.
  - **Retention and load (S-8.5).** Operational noise is removed after `ops_retention_days`; orders, fills, risk and
    the audit log are never removed. `scripts/load-test.py` measures this server.
- Migration 080. DEC-159, MW-53. Gaps: G-X-04, A-04, A-14, G15.
- Needs the owner (Gate C):
  - remote, backup key and dead-man URL;
  - the WAL script;
  - the first restore drill;
  - a 10-day DEMO run reconciled.
- Next: Phase 4 (learning spine).

## [1.13.0] · 2026-12-05 · Agent: Claude
- Phase 3b of the solution blueprint (security).
  - **Two-factor sign-in (S-8.3).** Authenticator-app codes at sign-in and when confirming a sensitive action.
    Each code works once. 10 recovery codes are shown once. An administrator can reset a lost phone, with a reason.
  - Set up from the account menu or Setup › Two-factor sign-in.
  - Policy (off by default): require two-factor sign-in for administrators, trading operations and risk approvers.
  - **Compromised-password check.** Policy, off by default: refuse passwords found in known breaches.
  - **Credential key provider (S-8.2).** `COREI_BROKER_KEY_COMMAND` fetches the key from an external key service
    instead of a file on this server. Health shows where the key comes from. Key rotation now covers two-factor
    secrets.
- Migration 079. DEC-158, MW-52. Gaps: G-C-08, A-11, G10.
- Two older user tests that never ran are running again.
- Added the UX backlog (UX-01..05) to fix after the last phase.
- Not verified, needs the owner:
  - an authenticator app on a real phone;
  - an external key service.
- Next: Phase 3c (off-site backups, monitoring, partitioning).

## [1.12.1] · 2026-12-05 · Agent: Claude
- Fix: tunnel-mode bridge nodes behind a site on Cloudflare. The installer opened SSH to the site's name, which
  resolves to Cloudflare and cannot carry SSH. New server setting `COREI_TUNNEL_HOST` (public IP or a DNS-only name)
  is the tunnel's SSH address.
- Bridge 0.44.1: the terminal pool's readiness probe no longer logs `KeyError: 'login'` (it was harmless).
- DEC-157, MW-51.
- Not verified: the laptop's tunnel end to end (owner: set the env, check port 22 from the laptop, re-enrol as Tunnel).

## [1.12.0] · 2026-12-05 · Agent: Claude
- Phase 3a of the solution blueprint (ledger and reconciliation).
  - **S-7.1 cash.** The broker balance is reconciled against an anchored ledger: the anchor (first broker read, or
    re-anchored by a person with a reason) plus every broker deal since plus cash movements a person records. An
    unexplained difference is a CASH_MISMATCH break. Upstox reports margin only, so its cash is shown as not
    comparable.
  - **Fees.** The broker's commission and fees on each fill are compared with the fee schedule in force
    (FEE_MISMATCH).
  - **Fill confirmation.** A broker fill with no broker deal after the confirmation window is a FILL_UNCONFIRMED
    break.
  - **Bridge 0.44.0.** Money rows (deposits, charges, corrections, …) are sent with their kind; COREI never treats
    them as trades.
  - **S-7.2 performance net of costs.** Commission, broker charges, swap, slippage and net per strategy and account;
    time-weighted return per account (deposits are not return).
  - Screens: Post-trade › Cash ledger; Strategies › Performance; three new reconciliation settings.
- Migration 078. DEC-156, MW-50. Gaps: PA-9, A-35, G-P4-04, G-P4-05, G02.
- Not verified, needs the owner:
  - installing bridge 0.44.0 on the terminal host (until then deposits and charges appear as balance differences);
  - a DEMO run reconciled end to end (Gate C).
- Next: Phase 3b (operator MFA, credential key provider), then 3c (off-site backups, monitoring, partitioning).

## [1.11.0] · 2026-12-05 · Agent: Claude
- Phase 2c of the solution blueprint (market-data resilience). Phase 2 is complete apart from the owner-dependent
  items listed under "not verified".
  - **S-2.1 failover.** Every trading feed of an instrument is ranked (`feed_rank`). The collector switches with a
    delay before switching and before restoring; a source far from the median of three or more peers is set aside;
    two sources that disagree are reported as a dispute. When no source is healthy the instrument freezes: new risk
    is refused, closing orders still pass. Every risk check records which source priced it.
  - **S-2.2 collector lease.** One collector holds the lease in PostgreSQL and collects; a second collector on
    another machine waits on standby and takes over when the lease is not renewed.
  - **S-2.5 nightly gap scan.** Minutes the market was open (sessions and closed days) with no stored bar are found
    per plan and day, and queued for backfill from broker history.
  - **S-2.3 / S-2.4 streams and depth.** One sequenced order book for every streaming feed: snapshot, deltas, a gap or
    a crossed book → no price until a fresh snapshot; depth kept to the declared levels.
  - Screen: Market data › Gaps & collector.
- Migration 077. DEC-155, MW-49.
- Not verified, needs the owner:
  - the Upstox V3 and crypto WebSocket clients, which need a new dependency (a WebSocket client; owner approval under
    "no new dependencies") and a live session to qualify;
  - order-book depth from MT5, which the Python API does not stream (needs the COREI EA);
  - running the second collector, which needs a second machine with `COREI_COLLECTOR_NODE` set.

## [1.10.0] · 2026-12-05 · Agent: Claude
- Phase 2b of the solution blueprint (venue spine, part 2).
  - **S-3.1 reference data.** Contracts are versioned automatically on every change (point in time), and every
    market keeps a calendar of closed days that stops orders. FX now honours holidays. US, LSE and XETRA sessions
    were added. Splits, bonus issues and consolidations back-adjust older prices and quantities; dividends are
    recorded. Screen: Setup › Connect › Reference data.
  - **S-3.2 cost engine.** Fee schedules are versioned per server, asset class or instrument; the most specific one
    in force on the day applies. They cover commission, exchange and regulatory fees, stamp duty, tax on charges,
    spread mark-up, swap with its triple day, funding and borrowing. Indian options use the statutory table. Every
    risk check records the estimate, and the backtest's cost model can be set to "schedule".
  - **Defect fixed.** The pre-trade check worked out the market without the account's platform, so MT5 FX and
    metal CFDs with no market setting were treated as always open (weekends included). FX hours and closed days now
    apply to them.
- Migration 076. DEC-154, MW-48. Not verified with real broker fee schedules (enter them from the broker's terms).

## [1.9.0] · 2026-12-05 · Agent: Claude
- Phase 2a of the solution blueprint (venue spine, part 1).
  - **S-1.1 adapter contract.** Every broker connection is now one adapter (`trading/adapters.py`: MT5 bridge,
    Upstox, Paper, FIX reader). Each has the same operations and passes failures to the engine as exactly one of
    three kinds: not sent, refused, outcome unknown. Each declares what it supports.
    - The order engine's send, look-up, cancel and amend paths go through the contract.
    - The conformance kit (`tests/test_adapter_contract.py`) runs each order adapter against a scripted transport.
    - The capability matrix is generated into `docs/PROVIDER_CAPABILITIES.md` (checked current) and shown under
      Setup › Connect › Provider capabilities.
  - **S-1.4 clock defect fixed.** MT5 deal times are on the trade server's clock, but were stored as UTC (VT
    Markets is UTC+2/+3, so reconciliation fills were hours off). The offset is now measured from every book reply,
    recorded for the connection, and used to store deals in UTC.
  - **S-1.5 static IP checked before orders.** A LIVE Upstox connection carries orders only when this server's
    egress IP equals the IP registered with the broker; with no registered IP, nothing is sent.
- DEC-153, MW-47. Not verified on a real terminal or broker. Per-symbol session hours are not available through the
  MT5 Python API (MQL5 only), so they need the COREI EA; recorded as a constraint.

## [1.8.0] · 2026-12-05 · Agent: Claude
- Phase 1 of the solution blueprint completed (order and risk spine).
  - **G16 firm-wide limits.** `MAX_FIRM_GROSS_EXPOSURE` and `MAX_FIRM_NET_EXPOSURE` (Firm scope) add up every
    account of a book, including working orders. Values are in the firm reporting currency, set under Risk ›
    Trading day & firm; these limits cannot be created until it is set. A firm-wide lock serialises the check:
    under concurrent orders only one gets the last of the limit, and the test proves this, failing without the
    lock. Missing FX rates block the order.
  - **S-5.7 per-exchange order rate.** Places, amends and cancels are counted per exchange per rolling second in
    PostgreSQL, so the count holds across processes and restarts. Indian broker APIs default to 10 (SEBI); each
    connection can override it. The Upstox X-Algo-Name header was already sent.
  - **S-6.2 Upstox unknown-outcome drills:**
    - no answer after sending → UNKNOWN, never re-sent, then found filled by tag;
    - never reached Upstox → stays UNKNOWN until an operator resolves it;
    - a restart after SUBMITTED → found working.

    The drills found and fixed a defect: an order found by its tag now records the broker's order ID (Upstox and
    MT5).
  - **S-1.6 broker permission.** The broker's own word on trading is kept per account: TradeAllowed from MT5 book
    reads, and active status plus exchange segments from the Upstox login. A LIVE order is refused when that
    record is missing, older than the set age (default 24 hours), says trading is off, or lacks the order's
    segment.
- Migration 075. DEC-152, MW-46.
- Not verified: Gate A DEMO evidence (a 10-day MT5 DEMO run and an amendment drill on the real DEMO account). These
  need the owner's terminal; record them in the evidence register when done.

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
