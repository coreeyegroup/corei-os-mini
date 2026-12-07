# Working on COREI-OS-MINI — rules for every agent and person

Several AI agents (Claude, ChatGPT/Codex and others) and people change this repository, often on the same day.
These rules keep releases from colliding and keep every change on record. CI enforces the numbered rules marked
**(checked)** with `scripts/release_check.py`; a pull request that breaks them cannot merge.

## 1. What the project is

An institutional, multi-provider, multi-asset trading platform (MT5 forex/CFD, Indian equities and F&O through Upstox,
FIX and REST brokers, crypto venues later) built as one modular application: FastAPI + PostgreSQL + React under
systemd. Start with `docs/ARCHITECTURE.md`, `docs/DECISIONS.md` and `docs/GAP_REGISTER.md`. Keep every option open:
never narrow a market, provider, feature or setting without the owner's explicit approval.

## 2. Sources of truth

| What | Where | Rule |
|---|---|---|
| Release version | `VERSION`, `backend/pyproject.toml`, `ui/package.json`, `ui/package-lock.json` (two places) | One value everywhere **(checked)** |
| What each release did and who built it | `CHANGELOG.md` | One entry per release: `## [x.y.z] · YYYY-MM-DD · Agent: <name>` **(checked)** |
| Decisions | `docs/DECISIONS.md` (`DEC-n`) | Each ID defined once **(checked)** |
| Gaps and work items | `docs/GAP_REGISTER.md` (gap IDs such as C-05, `MW-n` per release) | Each MW defined once **(checked)**; update the status of every gap you close |
| Database changes | `backend/sql/NNN_words.sql`, applied in order, never edited after merge | Unique numbers, new ones above main's last **(checked)** |
| Evidence of readiness | Evidence register (Setup › Team & alerts) | Records, never edits |

## 3. How to make a change

1. **Start from the latest main.** `git fetch origin && git switch -c <agent>/<topic> origin/main`, for example
   `claude/1.6.0-collaboration` or `codex/strategy-navigation`. Never commit to `main` directly; never force-push it.
2. **Build with tests.** Write the failing test first where you can. Run the whole suite, not only your test:
   - backend: `COREI_TEST_DATABASE_URL=postgresql://postgres:<pw>@localhost:5432/corei_test python -m pytest -q backend/tests`
   - UI: `npm test --prefix ui`
   - scripts: `python -m unittest discover -s scripts/tests`
3. **Take numbers last, from the latest main.** Just before opening the pull request, merge `origin/main` into your
   branch, then take:
   - the next version above main's `VERSION` (MINOR for a feature, PATCH for a fix) **(checked)**;
   - the next free `DEC-n`, `MW-n` and migration number. If main moved and now holds your number, renumber yours.
4. **Record the release** in the same pull request:
   - `CHANGELOG.md` entry naming the agent, what changed, gap IDs, and what was not verified;
   - `DEC-n` in `docs/DECISIONS.md` for any decision; `MW-n` line and gap statuses in `docs/GAP_REGISTER.md`.
5. **Check:** `python scripts/release_check.py --base origin/main` must print `OK`.
6. **Pull request:** fill in the template (agent, version, gap IDs, evidence, guardrails, verified / not verified).
7. **Merge only when green and current.** If main moved while CI ran, merge main again, re-take numbers if needed,
   re-run the tests and wait for CI again. After merge, CI tags the release `v<version>`.
8. **Commit messages** start with the version (`1.6.0: …`) and end with a trailer naming the agent:
   `Agent: Claude` / `Agent: Codex` / `Agent: <person>` (plus any co-author lines your tool requires).

## 4. Guardrails (never break these)

- No Kubernetes, Docker, Kafka or Redis. One modular application.
- No binary floating point for prices, quantities, money, P&L or risk; exact decimals.
- Trading logic uses market event time, not the machine clock.
- An order whose outcome is UNKNOWN (or an amendment left REPLACE_PENDING) is never sent again blindly.
- Risk can block; nothing bypasses a rejection or a kill switch.
- LIVE is off by default; do not change live configuration or enable LIVE trading.
- Every protected change is audited in the same transaction.
- No secrets in code, fixtures, logs, screenshots or docs.
- Every source file starts with a header docstring (why, purpose, must-never, dependencies, consumers). `scripts/release_check.py` fails when a backend file has no "Must never:" line (1.27.0).
- Claims are backed by tests; say what was not verified.

## 5. Deploying (owner's Ubuntu server)

```
cd /home/coreeye/corei-os-mini && git switch main && git pull --ff-only origin main && cat VERSION \
  && bash scripts/deploy-workstation.sh && sudo systemctl is-active corei-os-mini-workstation \
  && curl -fsS https://corei-os-mini.coreeye.in/api/workstation | python3 -m json.tool
```

## 6. Handing over

Another agent may pick up your work tomorrow. The `CHANGELOG.md` entry is the hand-over note: what changed, which gaps,
what is next, and what you could not verify.
