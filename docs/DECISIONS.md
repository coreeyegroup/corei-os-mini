# COREI-OS-MINI — Owner Decisions after Document Index v1.1

These decisions were made by the project owner after the v1.1 baseline. Where they conflict with
the baseline documents, these decisions govern. Blueprint decisions DEC-01 … DEC-17 remain in force
except where amended below.

| ID | Date | Decision | Supersedes / amends |
|---|---|---|---|
| DEC-18 | 10 Nov 2026 | **COREI-OS-MINI is a production trading platform, not a paper or demo prototype.** Live accounts may be registered and used. | Amends DEC-09 and the "paper-only" statements in Index v1.1, Master Work Prompt v1.1, Technology Inventory v1.3 and Process Flow v1.4 §5.7. |
| DEC-19 | 10 Nov 2026 | **Live order sending is governed by a firm-wide switch per environment (DEMO, LIVE), off by default.** Turning it on requires a recorded reason and typed confirmation of the environment name; every change is audited. An account sends orders only if its connection and provider are active, its permission is TRADING, its credential allows trading, a provider adapter exists, and the switch for its environment is on. | Implements Blueprint §13.3 kill controls at firm scope and principle 13 (explicit authorisation before live activity). |
| DEC-20 | 10 Nov 2026 | **The earlier configuration registries are removed and replaced** by one Configuration domain: providers, connections, accounts, instruments, symbol mappings, credentials, execution controls and an append-only audit log (migration 009). Existing configuration records were deleted, not migrated. | Replaces migrations 003–008 behaviour and the separate broker-account, connector-profile and terminal-installation screens. |
| DEC-21 | 10 Nov 2026 | **Launch platforms: MT5 and broker REST/WebSocket APIs.** MT5 logins are stored per account; REST API keys or OAuth clients are stored per connection. Other platforms are added as new adapter types. | Narrows Technology Inventory v1.3 §2 "Provider connection". |
| DEC-22 | 10 Nov 2026 | **Environment belongs to the connection** and is fixed after creation; every account inherits it. A connection's platform, provider and code are also fixed; changing them means creating a new connection. | Implements Blueprint §8.2 "an account cannot be silently rebound". |
| DEC-23 | 10 Nov 2026 | **Four roles, held in the database:** Administrator (users only), Trading operations (configuration and credentials; may turn order sending off), Risk approver (turns order sending on; approves strategy versions; activates deployments), Observer (read only). A user may hold several. Administrators cannot change their own roles, and at least one active administrator must remain. The existing server login becomes the first administrator on its first sign-in. | Implements Process Flow v1.4 §7 and Blueprint §15 role separation. |
| DEC-24 | 10 Nov 2026 | **Four-eyes on LIVE activation:** a deployment on a LIVE account must be activated by a different person from the one who proposed it. Strategy-version approval needs the Risk approver role but not a second person, so a single approver can work on DEMO. | Blueprint §15 "must not approve own … live activation change". |
| DEC-25 | 10 Nov 2026 | **Deployment matrix:** a strategy trades only through an explicit, ACTIVE deployment row of strategy version × instrument × account, which names its market-data source (any connection mapping that instrument for data). Approved strategy versions are immutable, enforced in the database. Any edit returns a deployment to PROPOSED. | Implements Blueprint §8.5 and DEC-12/DEC-13. |
| DEC-26 | 11 Nov 2026 | **An MT5 server and its addresses are stored once, on the connection; accounts point to it.** One connection per provider × environment × server. Adding an MT5 account is one step (login, password, server): the server's connection is reused when it exists — server names compared ignoring case and spacing — or created in the same transaction. Addresses the account brings that the connection lacks are added to it unticked, so other accounts are unaffected. | Implements Blueprint §8.2 (explicit account ↔ connection binding) while keeping the MT5 login → server order of work. |
| DEC-27 | 11 Nov 2026 | **Each MT5 account chooses how it uses its server's addresses**, switchable at any time without losing data: SERVER (the connection's ticked addresses in its order — default), FASTEST (the same, fastest by the latest latency test first) or ACCOUNT (its own ordered list, which must come from its server's addresses). An account's own list is kept when the mode is switched. If the broker drops addresses an account chose, they are skipped and flagged; if none remain the account falls back to the server's addresses and is flagged. One rule (`mt5_routing.py`) serves readiness, screens and the adapter. | New; keeps routing options open (more modes can be added to the same field). |
| DEC-28 | 11 Nov 2026 | **Latency is measured from the COREI server**, by TCP connect only (no MT5 handshake, no login, nothing sent): best and median of three attempts per address. Only public internet addresses are tested; private, loopback and reserved addresses are refused. Results are kept as append-only history per connection so routing can later use trends and, once the adapter exists, real order round-trip and slippage per account × address. | New. |
| DEC-29 | 11 Nov 2026 | **No option is narrowed at this stage.** Both MT5 connection methods stay available per connection (`adapter`: MTAPI_DIRECT — licensed SDK, no terminal — or TERMINAL_BRIDGE); own, firm and client accounts are all supported; e-mail, Telegram and webhook alerts are all supported. The choice is made per record and can be changed later. | Keeps owner decision 1 open without blocking other work. |
| DEC-30 | 11 Nov 2026 | **Facts the broker decides are read from the broker, not assumed.** Margin mode (hedging/netting), account group, leverage, stop-out, order/position caps and each symbol's rules (lot min/step/max, filling modes, stops level, trade mode) are stored with the time read and their source (BROKER or MANUAL). Trading is blocked while margin mode or the broker server clock is unknown. Every order is checked against the account's latest symbol rules before sending. | Implements Blueprint §8 account binding and prevents demo-works/live-rejects failures. |
| DEC-31 | 11 Nov 2026 | **Four-eyes on LIVE changes**: adding addresses to a LIVE connection, creating or reactivating one, replacing a LIVE credential and LIVE one-step account set-up become change requests that a different person must approve. Secrets in a request are encrypted and erased once decided. The policy is on by default; a Risk approver may switch it off with a recorded reason (alerted, and shown as a warning on every screen). | Extends DEC-24 to the address and credential paths a password could leak through. |
| DEC-32 | 11 Nov 2026 | **Step-up re-authentication** (password re-entered within the last 5 minutes, policy `reauth_minutes`) for saving or removing credentials, turning order sending ON, deciding approvals, changing policies and user administration. Turning order sending OFF never needs it. | New. |
| DEC-33 | 11 Nov 2026 | **Secrets:** each MT5 account may hold a master and an investor password; read-only jobs use the investor password. Every read of a stored secret is logged (append-only `cfg_credential_use`). Each ciphertext records the key id; `scripts/rotate-credential-key.py` re-encrypts everything in one transaction. Moving the key off the database host (key service or hardware key) remains recommended. | Extends the vault (0.8.0). |
| DEC-34 | 11 Nov 2026 | **Archive, do not delete,** providers, connections, accounts and account groups once they have history (deployments, credential use, latency or login records). Archived records are read-only, hidden from lists by default and restorable. | New. |
| DEC-35 | 11 Nov 2026 | **Client accounts** (managed for someone else) need a mandate reference before they may trade, and mandate expiry is tracked. Whether a licence is needed depends on the jurisdiction; legal advice is required before operating client accounts. | New; not legal advice. |
| DEC-36 | 11 Nov 2026 | **Indian broker APIs (SEBI retail algo framework, from 1 Apr 2026):** the account holder completes the broker's 2FA every trading day (OAuth redirect or TOTP + PIN, neither stored); tokens expire 03:30 IST; the token's client ID must equal the account's; the API app's registered static IP must equal this server's outbound IP; orders are rate-limited per connection (10/s). | New. |
| DEC-37 | 11 Nov 2026 | **Alerts** are queued in the same transaction as the change that causes them (durable outbox, retried 5 times) for LIVE changes, approvals needed, order-sending switches, connection/login failures, address fallbacks and expiries. | New. |
| DEC-38 | 11 Nov 2026 | **Order size is never fixed in configuration.** Each order's size is decided per order from the strategy, the signal's strength and the portfolio's risk (sizing policy: G-P3-06). Configuration holds only limits that are not ours to choose: the contract's smallest increment, and the broker's per-account, per-symbol minimum, step and maximum read from the broker. The pre-send check rounds the chosen size to the broker's step and refuses sizes the broker would reject. | Owner direction 11 Nov 2026: "lot … could not be fixed or narrow". |
| DEC-39 | 11 Nov 2026 | **Real data is read from MT5 through one read-only login** (investor password preferred, master only if none): account facts, server clock offset and every symbol's broker limits are stored with the read, the address that answered and every address tried. The password reaches the reader on stdin only; the reader never calls order methods. SDK fields are matched by name and the raw facts are always kept, so a symbol that cannot be normalised is listed, not lost. | Fills G-C-07 for MT5; the streaming adapter (G-P1-01) reuses the same login path. |
| DEC-40 | 11 Nov 2026 | **Infrastructure console with a spreadsheet-style PostgreSQL editor.** Administrators can view, filter, sort, edit, add and delete rows; every change needs a reason and a re-entered password, is checked against the value shown (refused if changed meanwhile) and logged before/after in the append-only `infra_data_edits` and the audit log. Secret columns are never returned; logs, secrets, sessions and migration history are always read-only; configuration tables with their own four-eyes and readiness screens are read-only unless the policy `infra_edit_controlled_tables` is turned on. The SQL console is one statement in a READ ONLY transaction with a 5 s limit. Services are shown, not restarted (the web service has no root rights). | Owner request 11 Nov 2026. |
| DEC-41 | 11 Nov 2026 | **Market data is stored in open-source layers only:** a daily journal of every message as received (gzip, fsync'd) → live prices in memory → recent ticks and bars in PostgreSQL (ticks split by day) → nightly Parquet history files read with DuckDB. The database never holds a price the journal lacks (the journal is written first in every batch). TimescaleDB is not used: its compression and continuous aggregates are not under an open-source licence. | Owner choice 11 Nov 2026: "open source and simplicity". |
| DEC-42 | 11 Nov 2026 | **Collection plans decide what is collected** (account × broker symbol × data types × bar timeframes × schedule × retention × quality rules) and are the only way collection starts. Every price carries the broker's time (converted to UTC with the server offset read at login), COREI's receive time and a sequence number. Bars are built by the collector from bid prices; broker history fills gaps only and never overwrites bars built from live prices. Starting a LIVE trading feed is four-eyes (policy `md_four_eyes_trading_feeds`). | |
| DEC-43 | 11 Nov 2026 | **Feed quality is measured continuously and acted on:** latency, silence, frozen prices, spread, spikes, update count and deviation from other sources of the same instrument, scored per minute. A primary trading feed with "switch" set moves to its backup after 30 s unhealthy (backup healthy) and back after 5 minutes healthy; every switch is an event and an alert. Every order check also checks the live price (age, spread, feed state). | |
| DEC-44 | 11 Nov 2026 | **Data integrity:** history files are written under a temporary name, row-counted with DuckDB, fingerprinted (SHA-256) and renamed before the rows leave PostgreSQL; every file is re-hashed nightly (changed or missing = CRITICAL alert); backups copy the database (pg_dump) and the files to COREI_BACKUP_DIR, never overwriting a good backup copy with a changed file, and warn when the backup is on the same disk. Disk use pauses research and monitoring plans before any trading feed is touched. | Owner requirement: "unseen core" and no silent data loss. |
| DEC-45 | 12 Nov 2026 | **One way to move around, live status everywhere** (after trader feedback that the workstation had too many layers). One top bar (menus, *Go to anything* = Ctrl K, live chips for feeds, order sending and approvals); one grouped rail with badges (a red number = something there needs attention); every screen has its sections in a list on its left; Home shows what needs attention with a button to each place. The rail shows a screen in place instead of piling up tabs; tabs, split groups, the navigator panel and the bottom panel stay available but are off by default. A failing screen shows an error card instead of blanking the workstation. Broker errors are explained in plain words with the next step; an error that retrying cannot fix (refused version, wrong password) is retried every 5 minutes and reported once, not per retry. | Pattern used by Bloomberg (command line), TradingView, MT5 and IBKR TWS: one primary navigation, a fast command search, persistent status. |
| DEC-46 | 12 Nov 2026 | **Dense workstation, VS Code / MT5 model** (owner feedback: card-and-tile pages felt like a school project). Activity bar with icons only and attention badges; a side bar with live content per area (Market: Market Watch with bid/ask/spread and up/down colouring, Feeds, sections; Setup: every section with counts and order-sending state; System: every database table with row counts); main area of dense tables; the Toolbox under it (Problems, Events, Journal, Activity) always available (Ctrl J); 22px status bar. 12px type, 22px rows, flat panels with 22px headers, no cards and no explanatory prose. Screens no longer repeat the section list the side bar already shows. Prices use the broker's digits when read, else the decimals the prices carry. | Replaces the card-style parts of DEC-45; keeps Ctrl K, badges and live status. |
| DEC-47 | 12 Nov 2026 | **The trading flow is the left bar, built in steps.** Eight stages, in the order a trade moves: 1 Market data → 2 Market intelligence → 3 Signals → 4 Strategies → 5 Risk → 6 Portfolio → 7 Execution (OMS/EMS) → 8 Post-trade. Each stage is a rail entry (numbered) and a screen listing its components, what each does, its build state (built / partly built / next / planned) and a link to the part that already works; *Build plan* lists every component by build step (1 Foundation … 7 Governance). Taken from the corei blueprint's trading logic and execution pipeline (D1–D9) without its infrastructure. Readiness is split: a platform's **data adapter** (MT5: built) and its **order adapter** (not built yet) are reported separately; the server clock is known when set on the connection *or* measured at login; a LIVE connection on a demo server (and the reverse) is a warning. Detail panels dock on the right instead of floating. | Owner request 12 Nov 2026; layout of institutional OMS/EMS (Bloomberg AIM/EMSX, Charles River, FlexTrade): pre-trade → order → execution → post-trade. |

| DEC-48 | 12 Nov 2026 | **One login at a time; stop at the first refusal.** A broker that answers a login (any ServerException) gives the same answer on every address, and repeated refused logins can block the account or the server's IP. The reader now stops at the first refusal instead of trying all 12 addresses × every MT5 build (up to 108 logins per attempt), reports the refusal code by name and number and the client build that got it, and the collector retries a refused login every 5 minutes instead of within seconds. Only network failures (timeout, socket) move on to the next address. The reader exits as soon as it has answered. A new MT5 connection takes its environment from the server name (…-Demo → DEMO). Backups use the newest installed pg_dump (an older one cannot dump a newer server). Detail windows move and resize freely, dock right or maximise. | Live incident 12 Nov 2026: ServerException 1035 after the OLD_VERSION fix, with a login storm from retries. |
| DEC-49 | 12 Nov 2026 | **Audit 12 Nov 2026 adopted (gap register section E).** CI runs the backend tests with pytest (the shared test set-up lives in conftest.py; CI had been red since 10 Nov). Every stored result needs a session. Order sending switched on while no order adapter exists is reported on Home and in the top bar ("no adapter"). The pre-LIVE gate is: working data login, order adapter, OMS state machine with UNKNOWN outcome, risk limits with reservations, reconciliation, per-account/strategy kill switch, tested restore. | Owner request: full audit, fix and push. |
| DEC-50 | 12 Nov 2026 | **Upstox market data through the same collector.** A Python reader (`md/upstox_reader.py`) speaks the MT5 reader's line protocol, so journal, quality, feed switching, bars and archive work unchanged. Quotes are polled from `/v2/market-quote/quotes` once a second (Upstox allows 50 requests/s; 500 keys per call) rather than the protobuf WebSocket: simpler, no new dependency, enough for 1-second data; the WebSocket stays an option for sub-second needs. The daily OAuth token is read with `session_token()` (logged as a credential use) and passed on stdin. Readiness: an OAuth account without today's login is a market-data blocker. Set-up checklist gives the order and flags a single-user firm with four-eyes on. | Owner: Upstox credentials added; prove the whole flow on real data while MT5 is blocked by the SDK. |
| DEC-51 | 12 Nov 2026 | **One entry point per account type; single-approver escape.** Accounts › *Add MT5 account* / *Add Upstox account* are the way in; each creates the connection (and for Upstox the broker) it needs, so nobody has to know the provider → connection → account model to start. Four-eyes stays on for LIVE changes. When the requester is the only active Risk approver, they may approve their own request with a written reason (≥ 8 characters), after re-authentication; the audit marks it `self_approved_only_approver` and the alert is critical. Rationale: a one-person firm was deadlocked (owner's VT Markets account on VTMarkets-Live 2 could never be approved); adding a second approver restores strict four-eyes automatically. | Owner, 12 Nov 2026: "once MT5 account is added it goes for approval — whose approval, why?" |
| DEC-52 | 12 Nov 2026 | **Every broker refusal is shown verbatim and audited.** `BrokerRefused` carries the HTTP status and the broker's own words (JSON error codes, or an edge-block page recognised by its Cloudflare markers), the login failure is written to the audit log and to the account, and an unauthenticated *API check* tells a blocked server apart from a wrong key before anyone logs in. Rationale: the operator saw "The broker refused the login." with no reason and could not tell a wrong secret from a blocked IP; neither could the auditor, since nothing was recorded. | Owner report 12 Nov 2026 after the first Upstox login attempt. |
| DEC-53 | 12 Nov 2026 | **Setup is one ordered path; brokers, servers and accounts are one tree.** The provider → connection → account model stays in the database and the API, but the operator meets it as one screen (the tree) and never has to create records in the right order by hand: the one-step account forms create what they need. Sections are numbered 1 Connect … 5 Administration in the side bar, in the Setup strip and in the checklist; Home shows the next step. Rationale: three sibling lists for one relationship was the main source of confusion reported on 12 Nov. | Owner, 12 Nov 2026: "neat clean clear flow, do not remove any features". |
| DEC-54 | 13 Nov 2026 | **MT5 is reached through the official terminal; the direct SDK stays as a fallback.** The licensed SDK reimplements MetaQuotes' private protocol and lost it twice in two days (OLD_VERSION, then unreadable replies after a successful login on MetaQuotes-Demo and VTMarkets-Live 3). The terminal is updated by MetaQuotes with the protocol, and MetaQuotes' MetaTrader5 Python package is the supported way to read it, so the bridge next to the terminal is the stable route; it is also the route the future order adapter will use (`order_send`). Cost: one Windows VPS (or Wine) per terminal and one terminal per simultaneously streaming login. The collector, journal, quality and archive are untouched because the bridge speaks the reader's line protocol. | Owner, 13 Nov 2026: "zoom out … check the technology, check other alternatives, we need stable connection". |
| DEC-55 | 14 Nov 2026 | **Provider-agnostic adapters; connections have roles; direct SDK primary.** A provider is anybody that gives prices or takes orders (broker, broker via MT5/MT4/cTrader, ECN, prime broker, fast feed, data vendor). COREI reaches each through an adapter from one catalogue (built: MT5 direct, MT5 terminal bridge, FIX 4.4/4.2, Upstox; planned: MT4 direct, cTrader Open API, LMAX, Rithmic, crypto exchanges, vendor feeds). Each connection is a *data source*, an *execution* connection or both: prices come from a few chosen data sources and are analysed once; signals go to the accounts by portfolio. FIX is the industry route for most institutional venues and many fast feeds, so it is built first after MT5. For MT5 the direct SDK is the primary method, as in institutional arbitrage platforms (Westernpips ships the same mtapi libraries), provided the licence includes updates; the terminal bridge (DEC-54) is the fallback for a broker the SDK has not caught up with. Next: cTrader Open API, MT4 direct, vendor fast feeds, order adapters (OMS), manager/MAM adapters. | Supersedes DEC-54's choice of default. Owner, 13 Nov 2026: "provider might be anybody … you narrow to MT5 and Upstox, now fit this professionally". |
| DEC-56 | 14 Nov 2026 | **Connectivity is one tree: technology › who › server/session › accounts.** Level 1 is the access technology (MT5, MT4, cTrader, FIX, broker & exchange APIs, fast feeds & data vendors, exchange direct & data centre), level 2 the provider and its server, FIX session or API, level 3 its accounts. The same tree can be grouped by provider type (broker, exchange, ECN, prime broker, liquidity provider, fast feed, data vendor, data centre). Each level shows its facts and the action that creates the next level, so set-up order is visible on screen. Planned technologies are shown greyed. The provider → connection → account model is unchanged underneath; a one-step *add who* creates provider and connection together. | Owner, 14 Nov 2026: "1 technology/provider … 2 who … 3 accounts … tree structure is good". Pattern: MT5 Navigator, FIX engine session trees, OMS venue maps. |
| DEC-57 | 14 Nov 2026 | **MT5: the server name is a fact of the account; the access point is a per-account choice by latency.** A login lives on one server name (set by the broker) and can use any of that server's access points. So the tree is MT5 › broker › accounts, server records are kept automatically, and each account routes to the fastest address by default, re-measured every 6 hours and before each login. Moving a login to another server is an explicit, audited action (LIVE needs approval). | Owner, 14 Nov 2026: brokers have 30–50+ servers; "we can't add each"; "each account should have option to modify servers". |
| DEC-58 | 14 Nov 2026 | **Prices are collected once per instrument from a quality source, stored, and analysed from the store; orders go to many accounts, each checked against its own quote.** Analysis never fetches on demand. Each execution account keeps a light monitoring feed so the pre-send check can refuse stale or wide prices at that broker. The market dashboard is organised in workspaces (all sources, per account, own). | Owner, 14 Nov 2026: "are we calculating live or storing … we collect from one quality source, but executing in multiple accounts". |
| DEC-59 | 14 Nov 2026 | **Symbols come from the provider; people pick, COREI names.** Each source keeps a catalogue of every symbol it offers, loaded from the provider (MT5 at login, Upstox daily file, FIX SecurityList). Collection plans are created by picking from it, with defaults that stay editable per plan. COREI suggests a common instrument name per symbol and links the same instrument across sources (instrument + symbol mapping), so strategies use one name whatever the source. | Owner, 14 Nov 2026: "why instruments are empty … why can't we get all those from provider?" |
| DEC-60 | 14 Nov 2026 | **MT5 via the official terminal when the SDK is older than the server.** The public mtapi SDK (NuGet 5.4850, May 2025) cannot read replies from servers on build 5370+. Until a current mtapi licence is bought, each affected account is read through the official MetaTrader 5 terminal under Wine on the server plus the COREI terminal bridge (127.0.0.1, pinned certificate, token). Test values for providers, instruments, groups, mappings and plans are applied by a script through the normal rules (dry run first, audit log, approvals). | Owner, 14 Nov 2026: "Still error MT5 SDK too old for this server … Fix this and enter the proper values". |
| DEC-61 | 14 Nov 2026 | **Connectivity follows the counterparty-first order: Provider › Server / session › Account, for every technology.** The provider is the legal counterparty; the server or session is how COREI reaches it (technology, environment, role, endpoint, app-level secrets); the account is held on that server (MT5 login, FIX Account <1>, API client ID) with its own login. MT5 now shows its server level like FIX and APIs (only servers you use appear, not the broker's whole list); an account still moves between servers of its broker. The tree opens grouped by provider; technology and provider-type groupings remain. Set-up is six steps: provider, server/session, account, login, test, collect. Supersedes the MT5 part of DEC-5x (accounts directly under the broker). | Owner, 14 Nov 2026: "connectivity is missing between provider-server-account … check the actual institutional professional standard flow and adopt it". |
| DEC-62 | 14 Nov 2026 | **Connectivity is Provider › Account › Server (supersedes DEC-61).** The account sits directly under its provider; the server it connects to is shown under the account. An MT5 account picks its one server from the broker's published list when it is added and can change it any time (fastest address by default); only servers in use are kept, never the broker's whole list (VTMarkets-Live 2, 3, 4 … are not listed unless an account uses them). FIX: the session under its accounts; API: the endpoint under its accounts. A FIX session or API with no account yet shows directly under the provider. | Owner, 14 Nov 2026: "we need technology / provider - account - server … every broker have many server we cant list all the server". |
| DEC-63 | 15 Nov 2026 | **One form per record, many entry points; tabs follow the flow.** Setup › Connectivity tabs: Tree · Providers · Accounts · Servers (provider › account › server). A provider is entered only in the provider form (Providers › New provider); the tree's + Provider and every "new provider" link open that same form, and after saving it offers step 2 (Add MT5 account, Add Upstox account, FIX session / other API). Accounts: the Add MT5 / Add Upstox / New account forms, opened from the tree, the provider or the Accounts tab. Servers: added with their account; FIX sessions and other APIs for an existing provider. The tree's technology view adds an MT5 account or a FIX session / API, never a provider. Names: Providers, Accounts, Servers everywhere (were Brokers, Broker accounts, Servers and APIs / Servers & sessions). | Owner, 15 Nov 2026: "add provider have two different input from two different point … remove duplicate and confusion". |
| DEC-64 | 15 Nov 2026 | **The technology is chosen per account, in one Add account form.** Provider › technology › account › server › login. Every technology is listed (those the provider offers first); MT4 and cTrader accounts and servers are recorded now (connectors planned); broker/exchange APIs start from presets (Upstox built; Angel One, Zerodha, Dhan, Fyers, other recorded). MT5 and Upstox continue in their dedicated forms. A provider records the technologies it offers. Servers are created with their account. See docs/SETUP_AUDIT_2026-11-15.md. | Owner, 15 Nov 2026: "vt market … provide account in mt4, mt5, ctrade … angle one … where you select the technology part? … complete set up audit". |
| DEC-65 | 15 Nov 2026 | **Delete permanently is always offered for providers, servers and accounts.** Beside Delete and Archive. It removes the record and everything attached (account: collected prices, bars, quality, events, plans, catalogue, broker reads, deployments, login; server: its accounts as above, symbol mappings, latency checks, login; provider: its servers as above). Typed code + reason; one audit-log entry lists what was removed. A plain Delete refused for history offers Delete permanently and Archive in place. | Owner, 15 Nov 2026: "when i asked for delete, then you must give option to delete … give all the feature, option, control open". |
| DEC-66 | 15 Nov 2026 | **Database editor in Setup › Administration.** Administrators browse every table and add, edit and delete rows; add, rename, retype, change and drop columns; create and drop tables. Each change needs a reason and the password re-entered, and is one audit-log entry. The database's own message is shown on refusal. Secrets (encrypted logins, password and session hashes) are shown hidden and changed from their own screens. Structure changes are not in the migration files. | Owner, 15 Nov 2026: "in postgrace give option to add/delete/ edit row / column". |
| DEC-67 | 15 Nov 2026 | **MT5 through the official terminal in a Docker container (preferred over host Wine).** `scripts/use-mt5-docker.sh <ACCOUNT_CODE> [installer]` builds `connectors/mt5-docker` (Debian + WineHQ + MT5 + Windows Python + MetaTrader5 + COREI bridge, KasmVNC view) and runs one container per account, ports on 127.0.0.1 only, restart on boot, then switches the account to the bridge. The host's Ubuntu packages and PPAs (e.g. libgd3:i386 from the PHP PPA blocking host Wine) are not involved. For LIVE production a Windows VPS with the official terminal + the same bridge, or a licensed mtapi, remain the most stable routes. | Owner, 15 Nov 2026: "please try any other alternate and best fit, we need stable connection". |
| DEC-68 | 15 Nov 2026 | **MT5 terminal push: the COREI EA.** A read-only MQL5 EA in any MT5 terminal sends login facts, the symbol list, ticks and requested history to COREI over HTTPS (`/api/md/push`, push token per server, terminal login must match the account); the collector processes the lines like any source; commands return as text lines. Connection method `TERMINAL_PUSH`; no MT5 password stored; no inbound port at the terminal. An optional method beside Direct SDK and Terminal bridge (owner, 15 Nov 2026: EAs have limitations for COREI's requirements, so the main architecture stays SDK / terminal bridge / Docker; the EA is kept as one option). See docs/MT5_TERMINAL_PUSH.md. | Owner, 15 Nov 2026: reference repo (EA + WebRequest pattern) "may get some idea … we need stable connection". |
| DEC-69 | 16 Nov 2026 | **Every MT5 account has ordered routes with automatic failover.** A route is one way in: Terminal bridge on a **Windows VPS** (direct, firewall open to COREI's IP only), Terminal bridge on a **Windows PC** (outbound SSH tunnel to the COREI server, no inbound port), Terminal bridge in **Docker** on the COREI server (Wine), **EA push** (optional) or the **Direct SDK**. Each bridge/push route has its own write-only encrypted token. The collector uses the first enabled route; after 2 failed sessions (or one permanent refusal) it moves to the next (FEED_SWITCH event, ROUTE_FALLBACK alert) and returns to the first at the next reconnect after 5 minutes. Each route can be tested on its own (a read through that route). An account with no routes keeps its server's method. `connectors/mt5-bridge/windows/setup-corei-bridge.ps1` sets up a Windows machine in one run. Rationale: the official terminal on Windows is the supported, stable way to reach MT5 (Wine is not supported by MetaQuotes and its anti-debug check rejects Wine 10 and early 11; the public SDK lags the servers), and an institutional set-up needs a second and third independent route, not one. | Owner, 16 Nov 2026: "we already have windows vps and even we can use local windows … keep ea options also … if one fails then need options to connect another … institutional grade production architecture". |
| DEC-70 | 16 Nov 2026 | **Stage 2 starts with a shared feature store, regimes, sessions and a screener.** A background cycle in the API process (every minute, `COREI_INTEL=off` to turn it off) takes each collected instrument's closed bars (the broker's own bars when there are more of them, else bars built from the source's M1), computes EMA 20/50/200, RSI 14, ATR 14, Bollinger 20/2, ADX 14 with ±DI, Kaufman efficiency, realised volatility and range position (version 1, pure functions), classifies the regime (trend up/down, range, transition, warming up) and the volatility (ATR% rank), and stores the snapshot per instrument × timeframe (M1…D1) and the per-bar history (M5 and up) in `intel_snapshot` / `intel_features`. The screener ranks instruments by an explainable attention score (feed quality × spread against ATR × movement and direction). Sessions (Sydney, Tokyo, London, New York, overlaps, rollover, weekend) follow each centre's time zone. Features are descriptive analytics in double precision, never order values; only bar times enter a feature. Next: economic calendar and holidays, correlation, then Stage 3 signals reading the same features. | Owner, 16 Nov 2026: "parallelly we need to proceed to next build market intelligence". Stage map: feature store was NEXT. |
| DEC-71 | 17 Nov 2026 | **Market intelligence covers many brokers, accounts and instruments as one workspace.** Added: feature version 2 (MACD, stochastic, Donchian, z-score; history kept per version), timeframe alignment, **Sources** (one canonical instrument from every broker account: deviation from the median of the sources, spread, latency, quality, best source), **Correlation** (returns, one source per instrument), **Strength** (FX currencies), **Watchlists** (a broker account's symbol, so brokers stay distinct), **Rules** on features checked on each newly closed bar (once per bar, cooldown, never on backfilled history; alert event INTEL_RULE), **Calendar** (manual or CSV, all-or-nothing import) with an event-risk flag per instrument, history retention and event window in the engine settings. Every change audited. An automatic calendar feed is not built (no licensed source chosen). | Owner, 17 Nov 2026: "market intelligence is still half done … list all the features, options, control … build it (consider multi broker, multi account, multi instrument)". |
| DEC-72 | 17 Nov 2026 | **Standard indicators stay fixed; strategies add their own lengths as custom indicators. Volume is collected and used. Market intelligence navigation is grouped.** The standard set (EMA 20/50/200, RSI 14, ATR 14, Bollinger 20/2, MACD 12/26/9…) is what the regime, the attention score and every screen read, so it does not change per user. Custom indicators (table intel_indicators, migration 030: EMA, SMA, RSI, ATR, ROC, z-score, Donchian, VWAP, Bollinger, MACD, stochastic; parameters within limits; per timeframe; unique key such as ema_9; audited) are computed by the engine beside it and can be used in rules and the screener; a rule's threshold can be another feature (ema_9 crosses above ema_21). Feature version 3 adds tick and real volume, relative volume 20, VWAP 20, deviation from VWAP, OBV and the bar's average spread (real volume where the broker has it, tick volume otherwise). Navigation: Overview · Analyse · Monitor · Configure (also in the side bar); engine controls moved to Configure › Engine settings; Get history needs no typed reason and has "for all"; screener columns are chosen by the operator (presets Standard, Trend, Momentum, Volatility, Volume, Cost). | Owner, 17 Nov 2026: "navigation, looks are confusing, few options are not working, also make sure we collect all available data, like volume … why ema values are fixed? do we need same ema for all strategy?" |
| DEC-73 | 17 Nov 2026 | **Many accounts do not mean many open terminals.** Market data is collected once per broker server (any one login), not once per account. Account reads (balance, positions, history) rotate through a pool of terminals: bridge 0.41.0 `--max-terminals` (default 20) keeps the most recently used logins open and closes the least recently used idle one when a new login is needed; streaming terminals are never closed (error BRIDGE_FULL when every slot streams). Only accounts that will trade keep a dedicated terminal. More capacity = more bridge nodes (each a Windows VPS or server with its own bridge and pool), sized by RAM (about 150–300 MB per terminal) rather than a fixed count. Alternatives for hundreds of trading accounts: a broker's Manager/Gateway API, or a licensed MT5 protocol API; both need the broker's or vendor's agreement. | Owner, 17 Nov 2026: "if we have 100+ account how this works ? … vps have limitation to open 5-7 terminals". |
| DEC-74 | 17 Nov 2026 | **Indian and other exchange-traded instruments carry where they trade, and collection follows exchange hours.** Instruments gain exchange, market (NSE, NSE_FO, NSE_CD, BSE, BSE_FO, MCX, FX, CRYPTO), ISIN, lot size, expiry, strike, option type, underlying and aliases (BANKNIFTY finds NIFTYBANK); migration 031. Market hours are a fixed registry in md/markets.py (local exchange time; MCX closes 23:30 IST in US summer, 23:55 otherwise); holidays are the provider's plus calendar HOLIDAY events in the market's currency. Plans on *Market hours* collect only then (from pre-open), and no stale-price alarm is raised while the plan's market is closed. The Upstox list loads by itself, the main indices and nearest futures are one click, the plan form searches the source's own list and creates a missing instrument from it. The "collector not built" note was wrong for Upstox (it is built since DEC-47) and is removed. | Owner, 17 Nov 2026: "we need to collect indian market data, eg nift 50, banknifty, fin nifty etc but under instrument its not mentioned … indian market we cant expect like forex". |
| DEC-75 | 17 Nov 2026 | **Bridge nodes: a machine running the MT5 bridge is registered once and enrols itself; accounts pick the node.** Setup › Bridge nodes issues a one-time code (about 100 bits, SHA-256 stored, 60 minutes, single use) and two PowerShell lines; install-corei-bridge.ps1 installs everything and the bridge registers itself over HTTPS (fingerprint, token, port, version, tunnel key), so no fingerprint or token is copied by hand. COREI checks a node with the bridge's new *ping* (no login, no terminal started; version, clock, pool). Routes may reference a node (cfg_account_routes.node_id, migration 032); a default node is attached to new MT5 accounts. Tunnel mode: COREI writes restricted authorized_keys lines (only 127.0.0.1:<its port>, no shell) to a file sshd reads for one system user, set up once with scripts/enable-bridge-tunnels.sh (sshd -t before reload). A web terminal into the VPS or the COREI server is not built: it would make the public website a remote shell into trading machines; the installer, the live status and the checks replace that console work. | Owner, 17 Nov 2026: "every time when i try to add account its asking for fingerprints and bridge token … trader dont have much infrastructure knowledge, so we should make the flow simple flexible … if possible give terminal in our webpage". |
| DEC-76 | 17 Nov 2026 | **The trading core runs Stages 3–7 end to end on paper.** Strategy runtime (each active deployment once per newly closed bar, same features as Stage 2) → signals (validated: fresh price, spread vs ATR, market open, event risk, duplicate, strength) → decision (target vs position) → risk (scoped kill switches incl. automatic on loss/drawdown limits; limits per firm/account/strategy/instrument/deployment, tightest applies; sizing fixed / % of equity with ATR stop / fixed value, rounded to the lot step) → order engine (idempotent client order ID from the intent, states incl. UNKNOWN resolved only by a person, append-only events) → paper fills at live bid/ask plus slippage → positions, P&L, exposure, equity. Backtest with the same algorithms, filled at the next bar's open. Deployments carry mode PAPER (default) or BROKER; BROKER orders are refused until the MT5 order adapter exists and order sending is on. All amounts NUMERIC/Decimal. Migration 033. | Owner, 17 Nov 2026: "list features, options, controls of signal intelligence, strategy intelligence, risk intelligence, portfolio intelligence, then execution intelligence … then build it". |
| DEC-77 | 17 Nov 2026 | **One frame for every stage, and a system map on Home.** Every stage screen shows its number, title, the question it answers, what comes in and goes out (links to the neighbours) and the same four groups: Overview, Work, Monitor, Configure, plus its stage map. Home shows the eight stages in order with a live figure each and the user's path (connect → collect → read → strategy → backtest → limits → deploy on paper → watch). docs/ARCHITECTURE.md and the shared specification describe the same structure. | Owner, 17 Nov 2026: "how can someone understand its architecture, structure, process flow … 1000+ users … neat clean process flow … do not downgrade … make it look simple". |
| DEC-78 | 18 Nov 2026 | **Real orders, demo and live: MT5 through the COREI terminal bridge, Upstox through its order API.** Bridge 0.43.0 adds modes *trade* (check, send, cancel, modify, SL/TP, close by ticket) and *book* (money, positions, working orders, deals, look-up by tag) with the master password, beside a running stream of the same login. Every order carries a 20-character tag (MT5 comment, Upstox tag) from its client order ID; the bridge refuses to send a tag it already finds in the terminal. On hedging accounts a COREI order is net: it closes COREI's own opposite positions (magic number) by ticket before opening the rest. Prices and volumes travel as decimal strings and become doubles only at the MetaTrader5 call, rounded to the symbol's digits and volume step. Risk replaces BROKER_ORDER_ADAPTER_NOT_BUILT with the account's real capability (ORDER_NEEDS_BRIDGE, ACCOUNT_NOT_PERMITTED_TO_TRADE, NO_BROKER_SYMBOL…); order sending stays OFF per environment until a Risk approver turns it on. | Owner, 17 Nov 2026: "build signal intelligence, Strategy intelligence, Risk intelligence, Portfolio intelligence, Execution intelligence (need full-fledged, both demo and real), Post-trade … build all full fledge feature, production grade". |
| DEC-79 | 18 Nov 2026 | **The dispatcher: SUBMITTED before sending, UNKNOWN when silent, look-ups by tag, never a resend.** BROKER orders stop at APPROVED in the order's transaction. A dispatcher thread (one per API process, woken at once, every 2 s otherwise; COREI_EXECUTION=off disables it) re-checks kill switches, order sending and the adapter, optionally pre-checks at the broker (MT5 order_check), commits SUBMITTED, then calls the broker outside any transaction. Failure classes: NotSent (nothing reached the broker: another route may be tried, the order is REJECTED with NOT_SENT), Refused (the broker said no: REJECTED with its code), Lost (sent, no answer: UNKNOWN). Working, cancel-pending, UNKNOWN and crash-orphaned SUBMITTED orders are looked up by tag (open orders, history, 7 days of deals); each deal becomes a fill once (unique per account and deal ticket). A person resolves an UNKNOWN order only when the broker shows nothing. | Owner, 17 Nov 2026: "build signal intelligence, Strategy intelligence, Risk intelligence, Portfolio intelligence, Execution intelligence (need full-fledged, both demo and real), Post-trade … build all full fledge feature, production grade". |
| DEC-80 | 18 Nov 2026 | **Four-eyes on LIVE orders.** Setting live_four_eyes: MANUAL (default: manual tickets on LIVE accounts wait), ALL (every LIVE order waits, also from strategies) or OFF. A waiting order is held at APPROVED until a Risk approver who did not place it releases it (audited); flattens never wait. The ticket asks for confirmation before any real order and calls out LIVE accounts. | Owner, 17 Nov 2026: "build signal intelligence, Strategy intelligence, Risk intelligence, Portfolio intelligence, Execution intelligence (need full-fledged, both demo and real), Post-trade … build all full fledge feature, production grade". |
| DEC-81 | 18 Nov 2026 | **Post-trade (Stage 8): broker book, reconciliation with breaks, TCA, journal, statements, audit trail.** The broker's money, positions, working orders and deals are kept (pt_broker_snapshots, pt_broker_deals matched to orders by tag). Every few minutes each account with real orders or positions is reconciled: COREI's real net positions vs the broker's (COREI's magic) → POSITION_MISMATCH / MISSING_AT_BROKER / NOT_IN_COREI; broker deals of COREI orders not applied → FILL_MISSING; trades placed outside COREI → EXTERNAL_TRADE; every account's positions vs its own fills → INTERNAL_POSITION. A break stays OPEN until a run matches (recorded as cleared) or a Risk approver applies the fill, adopts the position (a RECONCILE order, never sent), accepts or resolves it; an accepted break is not raised again while its values are the same; optionally the account kill switch engages on a position break. TCA: slippage against the arrival price in bp and money, latency avg/p95/max, fill and refusal rates, commission — by account, broker, instrument, strategy, hour, day, side, adapter, source or mode. Journal of round trips with excursions; daily statements with broker equity; order events searchable; CSV of each. Migration 034. | Owner, 17 Nov 2026: "build signal intelligence, Strategy intelligence, Risk intelligence, Portfolio intelligence, Execution intelligence (need full-fledged, both demo and real), Post-trade … build all full fledge feature, production grade". |
| DEC-82 | 18 Nov 2026 | **Risk adds margin, leverage, order value, price deviation and VaR limits, and stress scenarios.** Margin in use = position value ÷ account leverage (1 when unknown, i.e. fully paid), only the growing part of a position adds margin; the broker's own margin is shown beside it. Historical VaR and expected shortfall (confidence 90–99.5%, D1 by default, 250 bars) on the bars every held instrument shares; a missing history refuses a VaR-limited order (VAR_UNAVAILABLE) instead of guessing. Stress scenarios (built-in and the desk's own) shock positions by symbol, asset class, quote currency or everything. | Owner, 17 Nov 2026: "build signal intelligence, Strategy intelligence, Risk intelligence, Portfolio intelligence, Execution intelligence (need full-fledged, both demo and real), Post-trade … build all full fledge feature, production grade". |
| DEC-83 | 18 Nov 2026 | **Strategy intelligence adds optimisation with walk-forward, and drift.** Grid search (up to 400 combinations) on the backtest's own code ranked by Sharpe, net P&L, profit factor or return ÷ drawdown; walk-forward folds choose on the in-sample part only and trade the rest, with efficiency, profitable folds, parameter stability and a verdict (ROBUST / WEAK / FRAGILE). Results are advice; a person makes a new version. Drift compares each active deployment's live win rate, profit factor and average trade with the latest backtest of its version every cycle and alerts once on DRIFT; stopping is a person's decision. | Owner, 17 Nov 2026: "build signal intelligence, Strategy intelligence, Risk intelligence, Portfolio intelligence, Execution intelligence (need full-fledged, both demo and real), Post-trade … build all full fledge feature, production grade". |
| DEC-84 | 18 Nov 2026 | **Portfolio adds capital partitions, deployment weights, copy trading, smart routing, attribution and broker positions.** Partitions are COREI book-keeping per account (capital, weight, own drawdown limit, pause); a deployment sizes from its partition's equity (else the broker's equity for a real deployment, else paper equity) × its weight (0 stops new entries); rebalancing is equal, by weight or risk parity, previewed then applied with a reason. Copy links turn each master fill into one follower order (ratio, equity ratio or fixed; reverse; cap; symbol filter; paper or real) through the follower's own risk; copies are never copied and two accounts cannot copy each other. Routing for tickets: best price, lowest cost (price + measured slippage), first eligible, or split equally, recorded on the order. Attribution of realised P&L by strategy, deployment, instrument, account, source or mode. | Owner, 17 Nov 2026: "build signal intelligence, Strategy intelligence, Risk intelligence, Portfolio intelligence, Execution intelligence (need full-fledged, both demo and real), Post-trade … build all full fledge feature, production grade". |
| DEC-85 | 18 Nov 2026 | **End-to-end audit: five gaps closed.** (1) *Realign*: a strategy decision that was not executed (signal refused, order refused, rejected, cancelled or expired without a fill) is retried on the next closed bar while the target stands and nothing is working — at most realign_max_attempts in a row (default 3), never after an executed decision, so a stopped-out position stays out until a new signal; per deployment it can be switched off. (2) *Working order*: a new decision of a deployment is refused (WORKING_ORDER) while one of its orders is approved, sent, working, cancel-pending or UNKNOWN. (3) *Protective exits*: deployments carry stop-loss / take-profit in ATRs (a RISK_PCT size without its own stop uses its atr_multiple, so the stop it sizes for is the stop placed); MT5 orders carry them to the broker; paper and Upstox positions are watched by COREI every 2 s and closed (source PROTECT, allowed through kill switches). (4) *Broker exits*: deals with COREI's magic that close a position at the broker (stop-loss, take-profit, stop-out) are booked as fills of the strategy that opened it, traced through the opening deal's position ID; bridge 0.43.1 reports each deal's reason. (5) *Stale price*: risk refuses an order on a quote older than max_quote_age_seconds, except a real order that closes a position. Migration 035. | Owner, 18 Nov 2026: "check end to end flow, we have gaps, missing something, check and analyse, audit it and fix it". |
| DEC-86 | 18 Nov 2026 | **One bridge per machine port; a bridge too old for orders is never sent one; paper accounts reconcile internally; nodes are checked every 5 minutes.** Live finding: the VPS ran two COREI bridges on port 9443 (the first set-up and the vps-nys node). Whichever started last held the port, so routes pinned to the other certificate failed (VT Markets: BRIDGE_FINGERPRINT_MISMATCH), and the update script's port check passed on the wrong bridge. Bridge 0.43.2 binds its port exclusively and says PORT_IN_USE; setup and update scripts stop and disable any other COREI bridge set to the same port (reversible) and check that the bridge answering is this one, printing its fingerprint. A certificate mismatch now names whose certificate answered. Before an order or broker read COREI pings the bridge (cached 10 min) and refuses with BRIDGE_TOO_OLD below 0.43.0 — an older bridge would take the request for a price stream, and an order there would end UNKNOWN. Reconciliation reads the broker only for accounts that trade for real; paper-only accounts check positions against fills. COREI checks every bridge node every 5 minutes (version, clock, certificate). Enrolment takes the caller's address from Cloudflare's header and refuses a private or proxy address as a direct node's host. | Owner, 18 Nov 2026: "still no data … i clearly told to audit end to end flow, also check vt market account error". |
| DEC-87 | 18 Nov 2026 | **Every screen opens as one workspace: all features, options and controls on one page.** Market data, Market intelligence and Stages 3–8 open on *Workspace (all)*: every section of the screen — dashboards, work screens, monitors and settings — as a panel on one page, grouped (Overview · Work · Monitor · Configure, or the screen's own groups), with a sticky index to jump, Open all / Close all, and *Open alone* for one panel full-size. Closed panels are remembered per viewer and screen. Each panel has its own error boundary, so one failing panel never hides the others. The single-section view and the side-bar list stay. | Owner, 18 Nov 2026: "we need all the features, options, control on dashboard … all the options open on dashboard/workspace". |
| DEC-88 | 18 Nov 2026 | **Stage 3 owns the signal maths; Stage 4 combines signals; every formula is on the workspace.** Following the institutional split (features → forecasts → portfolio construction → risk → execution), a signal is a formula that turns features into a standard score (−100…+100) per instrument and bar with a horizon, computed for every collected instrument whether or not anything trades it, and researched on its own (IC, t-stat, hit rate, quintiles, cost). Strategies combine signals (SIGNAL_BLEND: weighted average, entry/exit bands); the existing algorithms stay. Every calculation of every stage is written once in a formula registry beside the code and shown in a *Calculations & formulas* panel per workspace, with live worked numbers where the stage has them (board, explain, blend preview, feature values). Research and previews end their windows at the newest stored bar (market time), never the machine clock. Scores are analytics (floats); money stays Decimal. | Owner, 18 Nov 2026: "1. market data, 2. features 3. signal 4 strategy etc, keep this flow, but i need everything calculation, equation, formula visible on workspace, keep all features, options control open". |
| DEC-89 | 18 Nov 2026 | **Signals before strategies, and an explicit handoff from strategies to execution.** Stage 3 keeps only the signal library and its analytics (dashboard, board with composite, explain, timeframes, research and ranking, correlation, flips); everything a running strategy produces — its signals, their checks, its decisions and their quality — belongs to Stage 4, where it is made. How a decision reaches Stage 7 is a per-deployment execution policy: AUTO (default; unchanged behaviour), APPROVE (the decision waits in the execution queue with its size, price terms and protective levels until a trader executes — full or smaller, market or limit — or declines it, or its window passes) or SIGNAL_ONLY (recorded with its size, never ordered); order type MARKET or LIMIT (marketable or passive, offset in ticks) and time in force. Executing re-reads the position (order = target − position now), runs the normal risk check and uses the automatic order's client order ID, so a decision can never be ordered twice; a newer decision supersedes a waiting one; realign never retries a non-AUTO decision. Policy changes are versioned and audited. P&L on the strategy desk is shown per account currency, never summed across currencies. | Owner, 18 Nov 2026: "still showing signal then strategy … execution intelligence look meaningless, from previous step we generated signal with all strategy, that should go to execution … signal intelligence and strategy intelligence need more features, options and control, also need visual polishing". |
| DEC-90 | 18 Nov 2026 | **Workspaces as in VS Code.** Every screen opens as its own tab (never replacing another) and stays mounted with its state; background tabs stop polling (`ViewVisible`). Each workspace has Split, New tab and New window at the top right; a detached page never writes the main layout and can open one panel alone (`section=`). Inside a stage, panels can be laid out in up to four horizontal panes (presets by purpose, drag between panes, move and split buttons, add/close pane, resizable widths), remembered per screen in the browser (a viewer convenience, not shared state). Nothing was removed: Workspace (all), Open alone, Open all / Close all, the section side bar and every panel are unchanged. | Owner, 18 Nov 2026: "multi workspace … market data, market intelligence, signal intelligence etc should open as separate workspace as in vs code … in each workspace, we need sub multi workspace, horizontal … option to open work space in new tab same browser, and new browser, give buttons in top right of the workspace". |
| DEC-91 | 18 Nov 2026 | **Sub-workspace = the domain's items as sub-tabs (supersedes the pane split of DEC-90).** Level 1: one main workspace tab per domain. Level 2: inside it, each item of that domain is a sub-tab; items open from the side bar, links and search, close, reopen, and split into up to four side-by-side panes with their own sub-tabs (drag between panes, resize). One component (`SubWorkspace`) serves every domain — the six stages, Market data, Market intelligence, Setup and Infrastructure — so navigation behaves the same everywhere. Hidden sub-tabs stay mounted (state kept) but do not poll; lists and the connection tree reload when shown again. Layout per domain is a per-viewer browser convenience. | Owner, 18 Nov 2026: "inside again you gave the same domain sub workspace its meaningless … workspace 1: market data, inside this we need sub workspace, this workspace opens items of market data … workspace2: market intelligence, it should have sub workspace this is for market intelligence items". |
| DEC-92 | 18 Nov 2026 | **Navigation is never repeated.** Level 1 (domains) appears only in the rail and the main tabs (and on Home). Level 2 (a domain's items) appears in that domain's side bar and as its sub-tabs — one list, one order (grouped Overview, Work, Monitor, Configure), the same labels; no chip index and no other domain's lists inside it. Domain tools that are not items (Market watch, Feeds, Tables) stay in that domain's side bar only. | Owner, 18 Nov 2026: "in all sub workspace all main items are repeating which not necessary … in market data, sub workspace alignment is missing, audit end to end". |
| DEC-93 | 18 Nov 2026 | **Every calculation is a graph of typed nodes (Calculation Graphs, the n8n pattern in our own code).** One model (purpose, nodes, wires, parameters) and one executor serve every stage: features, signals, strategy rules, sizing, protective levels, risk checks (extra refusals only; the built-in limits always run), allocation and measures. Nodes are our own pure functions with typed ports; indicators wrap intel.indicators. Free text is limited to our own expression grammar, parsed by our own recursive-descent parser (no eval, exec, Python AST or user code; no network, file, clock or database access inside a graph). Money is exact decimal: a float reaches a money, price or quantity port only through the explicit To decimal node. Point in time is proven per node by truncation tests. Versions DRAFT → PROPOSED → APPROVED → RETIRED; approved versions and the run record are frozen by database triggers (migration 038); deployments will pin a version; four-eyes for approval. The existing code stays the reference until a test proves a graph equals it (1e-9 for scores, to the cent for backtests); only then does the graph replace formula text and run in a stage. Phases 0.50 (engine) → 0.51 (signals) → 0.52 (editor) → 0.53 (strategies) → 0.54 (risk, sizing, portfolio, execution, post-trade) → 0.55 (features, market data). n8n's code is not used (Sustainable Use License); no workflow server. | Owner, 18 Nov 2026: "in many places signal, strategy (through out the flow) etc we are using formula, equation, calculations, expression … some can see front, some in background cant see … we need to build this flexible and scalable, so lets adopt n8n pattern"; then "now adopt this prompt and build". |
| DEC-94 | 19 Nov 2026 | **Execution algorithms: a parent order worked as child orders through the normal order engine.** TWAP (even slices), VWAP (slices weighted by the instrument's average volume in that time of day over the last days of stored M1 bars; equal weights without history), POV (participation × market volume since the start, from stored M1 bars; optionally finish at the end time) and ICEBERG (one visible clip; the next when it fills). Child size = target(now) − filled − working, rounded down to the instrument step; one child works at a time; a price cap holds children while the market is beyond it. Every child goes through oms.place (pre-trade risk check, idempotent client order ID `algo:<parent>:<n>`, append-only events); a refused or UNKNOWN child pauses the parent — a person resumes it (a fresh check) or cancels it; nothing is ever re-sent. A decision waiting in the execution queue can be worked by an algorithm (the parent carries the intent, unique, so it is never worked twice) and the deployment's next decision waits for it. Scheduling uses the operational clock (execution happens in real time); POV and VWAP volumes come from stored market bars. Migration 039; every change audited. Also: working orders can be amended (limit/stop price, SL/TP, a smaller paper quantity) with the price checks re-run; real MT5 orders are amended at the broker first (TRADE_ACTION_MODIFY) and recorded only when accepted; Upstox orders are cancelled and replaced. | Owner, 19 Nov 2026: "execution is not yet build, fix it". |
| DEC-95 | 19 Nov 2026 | **Graphs reach the stages: on screen everywhere, bound to signals, run as strategies.** The graph canvas (React Flow, @xyflow/react 12.12.1, MIT) shows every graph with each node's value on a chosen bar; a plain list of the same steps works without a canvas. Built-ins: the 12 library signals, 6 features and 2 strategy rules, each proven equal to its code on every bar. A signal definition may be bound to an approved SIGNAL graph (calc_bindings; it is then scored by the graph wherever the platform scores it). A strategy version may use algorithm GRAPH: an approved STRATEGY_RULE version is pinned inside it (definition and hash, checked on every load), and the runtime and the backtest run it with the algorithms' target state machine. Risk, sizing, allocation and measure graphs can be drafted, checked and approved; binding them into their stages follows in their phase. | Owner, 19 Nov 2026: "still n8n format is not implemented". |
| DEC-96 | 19 Nov 2026 | **Every calculation present as nodes and wires: one platform flow, and every formula as a graph.** A main workspace *Calculation flow* draws the platform as one workflow (stages as groups, each of the 101 calculations of the formula registry as a node, wired where one feeds another, live feature and signal values on one instrument) and every formula as its own graph (inputs → steps → result) that the server works out in the platform's expression language for the numbers typed (`calc/formula_graphs.py`, `/api/calc/formulas`, `/api/calc/formulas/{id}/evaluate`, `/api/calc/flow`, `/api/calc/flow/live`). A test checks that every registry entry has a formula graph and that every graph works out on its example. These formula graphs explain and let people check the arithmetic; the code that trades stays the reference (money exact there), and bar-by-bar executable graphs (DEC-93) remain the ones that can run in a stage. Canvases are mounted only while on screen and fit once per graph, so screens do not flicker or jump. | Owner, 19 Nov 2026: "screen are glitching … we need n8n type where every calculation, formula, equation present" — and, asked, "both" (one flow canvas and every formula as a graph). |

## Still required before the first live order

DEC-18 removes the paper-only restriction; it does not by itself make live trading ready. The
blueprint's acceptance criteria (§18) still apply. Before the LIVE switch is turned on, the
following must exist and be verified: a provider adapter, the order lifecycle with UNKNOWN-outcome
handling, signals from live data, risk limits, and reconciliation — built in 0.45 (DEC-78 … DEC-81) and covered
by tests against a scripted broker. Still to be shown on a demo account before LIVE: a run of real demo orders
through each bridge node (send, partial, cancel, a lost answer resolved by look-up, reconciliation matched), and
the go-live evidence in docs/GAP_REGISTER.md. Roles and four-eyes activation are in place (DEC-23, DEC-24).

## DEC-97 · Pre-LIVE policy, book isolation and ledger protection (release 0.53.0, 23 Nov 2026)

Context: two independent audits of commit 673ccf3 found LIVE order sending on with no risk limits, paper results in
broker risk inputs, reconciliation clearing breaks that aged out of a 3-day window, and an editor able to change the
trading ledger. Decision (engineering, within the existing guardrails; numeric limit values remain owner decision 5):
1. Every risk figure used for a decision is taken from one book (PAPER or BROKER); consolidated figures are reporting only.
2. Unknown values (no mark, no FX, no broker equity) refuse risk-increasing orders; they are never read as zero.
3. LIVE order sending needs the pre-LIVE policy (limits; four-eyes ALL; two risk approvers; an alert channel). The last
   three may be waived only by a recorded exception of at most 30 days. The policy is enforced again at dispatch for
   orders that add risk. COREI never turns order sending off by itself.
4. The trading ledger is written only by domain code; both editors enforce one policy (db_policy.py).
5. Order rate limiting is in-process (one API process owns dispatch). A second sending process requires a shared
   limiter first. Status: accepted.

## DEC-98 · Market data means what it says (release 0.54.0, 23 Nov 2026)

Context: the Stage 1 audit found a trading feed collecting nothing for days while shown green, bars bucketed by
receipt time and UTC-aligned for Indian markets, Upstox day volume summed per quote, and feed quality unused by risk.
Decision (engineering; owner decisions on price storage and history rebuild remain open):
1. Every active plan has one health state (md_plan_health), shown in words everywhere; screens and the header count
   plan problems, not only collectors. A symbol missing from its source's list is never subscribed or backfilled.
2. New bars state how they were made (price basis, volume kind, anchor, time basis, derivation). Session markets align
   to the exchange open; exchange instruments use the last trade and the day-volume increase; FX keeps bid and UTC.
   Bars stored before 0.54.0 are not rewritten (labels NULL) — rebuilding history is an owner decision.
3. A risk-increasing order is refused when its feed is INVALID_SYMBOL, ERROR, OFFLINE or STALE, or scored below 40
   in the last minute (policies md_block_states, md_min_quality_score; 0 turns the score rule off). Reducing orders
   pass. Instruments without a plan keep the price-age check only.
4. Automatic backfill backs off after repeated failures; manual backfill is unchanged.
5. The journal replay check is read-only; it never repairs. Status: accepted.

## DEC-99 · Features describe the market they come from (release 0.55.0, 23 Nov 2026)

Context: the Stage 2 audit found week-old broker D1 bars shown as current, UTC-cut Indian hours, an FX trading year
for every market, an empty calendar and a regime no trading decision read.
Decision (engineering defaults chosen by the owner's request to proceed; reversible):
1. One bucket function for Stage 1 and Stage 2; feature version 4 starts its own history (versions 1–3 kept).
2. Bar-source policy shared by the engine, the runtime and the backtest: broker bars when as recent and as many;
   otherwise their history continued with M1-built bars on the broker's own grid (MIXED); never a series that stopped.
3. Freshness is judged by the market's hours and holidays, not by when the engine last ran.
4. Regime and volatility filters are strategy parameters, empty (off) by default, applied inside the algorithm walk
   so backtest and live agree; exits are never blocked.
5. Exchange holidays come from Upstox on request; the economic calendar stays manual/CSV until a provider is chosen.
6. The engine stays in the API process with a run lock and incremental compute; a separate service is deferred.
Status: accepted.

## DEC-100 · A signal is believed only after it survives an honest test (release 0.56.0, 24 Nov 2026)

Context: the Stage 3 audit found research that counted overlapping returns as independent, called a signal PREDICTIVE
on in-sample evidence alone, showed edges before cost, and ~900 side flips a day on M5 from scores wobbling around
their thresholds; strategy-signal quality ignored the spread.
Decision:
1. Research: t-statistic with n ÷ h observations; PREDICTIVE needs the IC to keep its sign (≥ half its size) on the last
   30% of bars; net edge = edge − spread; ranking many signals shows the expected count of chance winners.
2. Hysteresis is a definition setting (exit threshold), empty by default (the behaviour before); sides are walked
   from the window start, so the same bars give the same sides.
3. Scores whose bar is late or stale (Stage 2 freshness) are shown but do not vote in a composite.
4. Strategy-signal quality is reported net of the spread paid at the decision, and manual signals are measured from
   the bar they fell in.
Status: accepted.


## DEC-101 · A workspace runs its own runs, and only its own (release 0.57.0, 25 Nov 2026)

Context: My Workspace saved a per-user layout and could launch a read-only scan, but could not run anything. Starting
real work meant visiting Strategies, Execution and Risk separately, and nothing stopped two desks from driving the
same strategy on the same account (duplicate orders). The owner asked for one simplified, customisable control desk:
Input, Processing and Output, then Start, Pause and Stop, then Results. It had to be shared with an owner; Start had to
offer both "create runs" and "adopt existing deployments"; and nothing already built could be lost.
Decision:
1. A control desk (`ws_workspaces`) is shared by default and held by an owner (it can be made private). It stores
   input (data connections, the first one primary; instruments; timeframes), processing (strategies on approved versions,
   sizing, protection, decision expiry) and output (environment Observe / Paper / Broker DEMO / LIVE, hand-off,
   accounts, order type, approval window, stop policy).
2. A run is a deployment, one per strategy × instrument × account (the existing unique key). The workspace links it as
   OWNED (it created the run), ADOPTED (an existing deployment, adopted only with explicit confirmation) or WATCH
   (shown, never controlled). A partial unique index allows one controller per deployment.
3. Validate lists every check by stage with why and a fix. Start, Resume and Apply follow the Strategies rules: the
   Risk approver role; structural blockers hold a run; on LIVE the person who starts must differ from the person who
   last changed the settings. A workspace reads the DEMO and LIVE order-sending controls and never switches them.
4. Stop first pauses every controlled run (committed), then applies the policy through the OMS: keep everything, cancel
   working orders, or close positions (closing must be confirmed). An order with an UNKNOWN outcome is never cancelled;
   it is listed for resolution. Emergency stop engages a deployment-scoped kill switch on each controlled run; the
   switches are released in Risk.
5. Changes to a running or paused desk are staged. Review shows running → staged and validates again; Apply converges
   the runs: it creates new ones, updates the ones it owns, and pauses and releases runs no longer in the settings.
6. The timeframe stays a property of the strategy version (the deployment key has no timeframe). The desk's timeframes
   filter which strategies run and show why one is left out. One strategy cannot run on two timeframes on the same
   account and instrument without a second strategy version.
7. Saved per-user layouts, their research scan and the deployment mapping remain under "Saved layouts". A layout can
   be imported into a control desk on request.
Status: accepted.

## DEC-102 · Evidence before approval, limits before orders, chosen by profile (release 0.58.0, 25 Nov 2026)

Context: on 25 Nov 2026 the server had 9 strategies: 8 draft, none ever backtested. Any version could be approved with
no evidence, and DEMO and LIVE order sending were on with zero risk limits. The owner asked for strategy and risk to be
built together, at best fit for retail, professional and institutional users, with every option kept open.
Decision:
1. Two governance policies, each a profile (None, Retail, Professional, Institutional) plus optional single-value
   overrides, changed by a risk approver with a reason (audited). The default is Professional. None is a sandbox: no
   gate. The test suites use it, apart from the governance tests.
2. Approval of a version needs a backtest of its exact algorithm, parameters and timeframe, and that backtest must
   meet the profile: minimum trades and history; costs charged; net after costs > 0; the last 30% of trades net ≥ 0
   (out of sample); a drawdown cap. Editing a draft voids its backtest. Where the profile allows it, a risk approver
   may approve by a recorded exception (reason stored on the version and audited); Institutional allows none. The
   evidence is stored on the version at approval.
3. Running a version on LIVE needs its paper record (days and closed trades of its paper runs). This is checked when a
   LIVE broker deployment is activated, in a workspace plan and at a workspace's activation.
4. DEMO trading accounts need the risk-minimum limits of the profile before DEMO order sending can be switched on and
   before a workspace starts on DEMO. Institutional also enforces this at the dispatcher. The LIVE rules (pre-LIVE
   policy) are unchanged.
5. Limit presets are sized from an account's equity (the broker's reported equity, else COREI's book, else a figure
   entered by hand). They are previewed first and only create or tighten limits; a tighter existing limit is kept.
6. A daily-loss limit set on a strategy or a run is compared with those runs' own loss (not the account's). When it is
   breached, a kill switch stops only those runs. Account-level limits work as before.
7. Timeframes: a version is copied to another timeframe as a new draft strategy with its own evidence (a result on one
   timeframe says nothing about another). The deployment key is unchanged.
8. A workspace plan refuses a fixed size that every order would breach (order quantity or order value against the
   limits) and shows the order value it would send.
Status: accepted.

## DEC-103 · Setup is a computed path with chosen strictness (release 0.59.0, 26 Nov 2026)

Context: the platform had every feature but no systematic flow. Setup listed 17 sections with no order and no "done",
objects lived in several places, and on 25 Nov order sending was on with zero risk limits. The owner asked for all
three tracks (Paper, DEMO, LIVE), a production-grade landing, a menu in work order, and enforcement selectable from
flexible to fully hard, with bypass possible even on LIVE when the firm chooses.
Decision:
1. Setup is eight steps per track: people and alerts, brokers and accounts, instruments and symbols, market data,
   risk, strategies on evidence, paper record, order sending. Each step's status is computed from real data on every
   read and is never ticked by hand, so a dead feed or a deleted limit reopens its step at once.
2. Each step on each track has a level: off, warn, soft (the person overrides with a reason), supervised (a second
   person approves the override) or hard (no override; only changing the level lets it through). The presets are
   Recommended (Paper light, DEMO soft, LIVE supervised/hard), All warn, Strict and All off (a sandbox).
3. An override covers one step on one track, optionally one account. It is time-boxed (default 24 h; at most 7 days
   on Paper and DEMO and 24 h on LIVE by default), revocable, shown in the header and the report, and audited. A hard
   gate ignores an override granted while it was softer.
4. The gates are checked when order sending is switched on, when a deployment is activated and in a workspace plan
   (narrowed to the accounts, instruments and strategies involved). Hard gates are also checked at the order
   dispatcher (cached 30 s). The pre-LIVE policy and the evidence and risk profiles stay in force; gates decide how
   strictly their outcome holds an action.
5. Gate levels are changed by an Administrator or a Risk approver with a reason. Tightening applies at once;
   loosening a LIVE level (or the LIVE override maximum) waits for a second person.
6. Landing: until the firm's target track (DEMO by default) is set up, a session opened without a chosen view starts on
   the Setup path once per browser session. The header shows "Setup DEMO n/8" at all times.
7. The menu follows the work: 1 Setup, 2 Connect, 3 Markets, 4 Risk, 5 Strategies, 6 Run, 7 Settings, 8 Admin. Each
   object keeps one home; items owned by a stage (market data plans, risk limits, kill switches, workspaces) are links
   to that stage, not copies.
Status: accepted.

## DEC-104 · Paper accounts are real accounts on COREI's simulator (release 0.60.0, 26 Nov 2026)

Context: paper trading was a book inside a broker account. A broker login was needed, every book started from one
firm-wide amount in the broker account's currency, and paper fills cost nothing. The owner asked for many paper
accounts, each able to trade any instrument with any strategy, suitable for international forex and the Indian market,
with a chosen currency and amount, keeping every option open.
Decision:
1. A paper account is a cfg_accounts row on COREI's built-in simulator connection. That connection has the new
   environment PAPER, the platform SIMULATOR and the provider kind SIMULATOR, and is created on first use. Every stage
   works on it unchanged. It is ready at once (no broker, login or adapter) and can never send to a broker: BROKER mode
   is a structural blocker for its deployments and a risk refusal for its orders.
2. Its currency (any ISO code) and starting amount are its portfolio capital. Funds can be changed (audited). "Start
   again" makes a new account with the same settings and any new amount or currency; the old one is archived with its
   history, never wiped.
3. Markets: any instrument, forex and metals, Indian markets (NSE, BSE, MCX, NCDEX or INR-quoted) or a custom list
   (asset classes, markets, instruments). This is enforced in the pre-trade risk check; closing a position is always
   allowed.
4. Fills use the live price of the instrument's feed (or a chosen price-source connection) plus the account's own
   slippage. Costs per fill are a commission per lot, a % of traded value (Indian brokerage and charges) and a minimum,
   in the account currency and converted to the quote currency. The fill keeps its gross P&L and its cost apart;
   positions and equity are net.
5. FX conversion, in order: a collected pair (direct or inverse), a cross through USD or EUR, then rates a person
   enters (cfg_fx_rates, risk approver, audited). A holding no rate converts is reported as not valued, never guessed.
6. Optional risk limits are sized on the paper amount when the account is created (Retail, Professional or
   Institutional preset).
Status: accepted.

## DEC-105 · Paper account page, account-wide settings and a VS Code-style top bar (release 0.61.0, 26 Nov 2026)

Context: a paper account could be created but not opened; Settings held only appearance; the top bar was designed at
the start of the project and showed neither engaged kill switches nor unresolved orders, and had no layout controls.

Decision:
1. **Paper account page.** Each paper account opens like a broker account: Balance (start + realised), Equity,
   Open P&L, Realised, Return / drawdown, Exposure / leverage, Win rate; tabs Positions (Close), Orders (Cancel),
   History, Performance (statistics and an equity curve), Runs, Activity; and an order ticket. Every request from this
   page carries mode PAPER; the ticket has its own idempotency key, so a double click is one order. Served by
   `GET /api/trading/paper-accounts/{id}` (404 for a broker account).
2. **Settings, VS Code style.** Search, categories, a description per setting, a modified marker and reset, and a scope
   label: *this browser* (appearance, layout), *my account* (saved to `operator/prefs` key `settings.v1`: time zone,
   12/24-hour clock, date order, Indian or international number grouping, order confirmation, default quantity,
   default paper account, start page, top-bar items), *firm* (links to the audited pages that own them, with who may
   change them). Settings change only how things are shown and confirmed, never trading state; trading logic keeps
   market event time whatever zone is chosen.
3. **Top bar.** Left: safety status. Engaged kill switches and UNKNOWN orders are always shown (cannot be hidden);
   feeds, order sending, approvals, setup, running workspaces and a market clock (FX and NSE session markers, display
   only) can each be hidden. Right, as in VS Code: toggles for the side bar, panel and inspector, a customise-layout
   menu (visibility, focus mode, top-bar items), a notifications bell over the attention list, a settings gear
   (Ctrl+,) and an account menu (roles, users & password, sign out). Served by `GET /api/trading/topbar`.
4. Amounts on screen are formatted from exact decimal strings (BigInt half-up rounding); no binary float is used for a
   value shown as money.

Status: accepted.

## DEC-106 · VS Code workbench conventions: help behind ⓘ, standard menus, secondary side bar, one metric set (release 0.62.0, 26 Nov 2026)

Context: every screen repeated its explanation (two to four lines); with the side bar hidden, Market data and System
showed their section column stacked above the content (a large empty block); Settings showed its categories twice;
the menu bar used six custom menus; the right side bar held only the attention list; sizes and fonts differed by screen.

Decision (reference: VS Code defaults, used daily by most developers for long sessions):
1. **Explanations behind ⓘ.** Page and stage headers are one line (crumb › title ⓘ); the stage question and hand-off
   are in the ⓘ. Long explanatory notes show one line with ⓘ and open on click. Settings › Appearance › Help text
   "Always shown" restores the full text. Warnings, errors and blocking reasons are never hidden.
2. **One navigation per screen.** The side bar lists a screen's sections; the screen's own sub-tabs remain when it is
   hidden; the old section column and the second section strip are removed. Settings uses the side bar as its table
   of contents.
3. **Menus: View, Go, Window, Help** with grouped items and check marks (as VS Code); optional single ☰ (Settings ›
   Layout › Menu bar).
4. **Secondary side bar** (right, Ctrl+Alt+B): Attention, Accounts (equity, day P&L), Open positions, Working orders,
   Watchlist; read-only, each row opens its page.
5. **Metrics:** system UI font at 13px default, activity bar 48px with 24px icons, side-bar title 35px, view headers
   22px, rows 22px, tabs 30px (35px comfortable), icon-only editor actions, one accent for primary buttons;
   Ctrl+= / Ctrl+- change text size.

Status: accepted.

## DEC-107 · Paper accounts belong to Portfolio; one visual scale end to end (release 0.63.0, 27 Nov 2026)

Context: paper accounts (list, account page, ticket) lived in Setup, while Portfolio kept an older "Paper capital"
tab and a "Set starting paper capital" button that actually set the capital COREI assumes for *broker* accounts. A
visual audit (headless Chrome, every screen) found: one icon shared by three areas and tiny stage digits in the
activity bar; 30px editor tabs; "My desks" / "My Workspaces" naming; tiles stretching to different shapes per screen;
font sizes fixed in many stylesheets (11–12px) that ignored the chosen text size; monospace in lists.

Decision:
1. **Portfolio › Overview › Paper accounts** holds the list, account page and paper ticket. Setup's "Paper accounts ↗"
   opens it there; the old address redirects. Portfolio's "Paper capital" becomes **Estimate capital** (what it is: the
   starting equity assumed for a broker account without its own amount); a paper account's card links to its page
   instead. `GET /trading/portfolio/accounts` marks paper accounts (`paper: true`).
2. **One scale:** body = chosen text size (13px default), secondary −1px, labels 11px, KPI values +3px. Heights: top bar
   32, editor tabs 35 (VS Code), sub-tabs 30, controls 24, rows 22–24. KPI tiles one size everywhere (150–190px).
   Lists use the UI font with tabular figures; monospace stays for code, consoles and equations.
3. **Activity bar:** a distinct icon per area (home, panels, chart, lens, antenna, target, pen, shield, pie, send,
   check-document, nodes, pulse, wrench, server, gear), VS Code active marker, stage number in the tooltip and on the tab.
4. Names: "My workspaces" everywhere.

Status: accepted.

## DEC-108 · Compact by default; one definition per component (release 0.64.0, 27 Nov 2026)

Context: the owner's live window (about 740px wide) showed Settings at three lines per setting, horizontal scrollbars
covering the tab labels, a 280px side bar that was mostly empty, and market-data tiles with clipped labels. The cause
under the visible mess: several style layers (0.57 → 0.63.1) each redefined the same components with `!important`, so
fixes in one layer were silently overruled by another.

Decision:
1. **Compact is the default** (Comfortable keeps VS Code's larger sizes): tabs 30px (35 comfortable), sub-tabs 26px,
   controls 22px, rows 18–22px, activity bar 40px, side-bar titles 30px, spacing 4 / 6 / 8, panel 130px by default.
2. **Thin scrollbars** (7px) everywhere; tab strips scroll by wheel or trackpad with no scrollbar over their labels.
3. **Settings: one row per setting** — title (with where it is kept) · control · description · ↺ reset; the full
   description is on hover; on narrow windows the description goes under the row.
4. **Side bars cap at about a quarter of a narrow window**; the chosen width applies on wide screens.
5. **One definition per component:** superseded Settings rules were deleted rather than overridden again.

Status: accepted.

## DEC-109 · Integration gateway for CORE-AI, n8n and other applications; password minimum 2 (release 0.65.0, 27 Nov 2026)

Context: the owner asked for a professional integration layer so CORE-AI, n8n, AI agents and scripts can read COREI's
data, run analysis, propose signals and place test orders, each with its own key and administrator-chosen permissions;
and for workstation passwords to need only 2 characters.

Decision:
1. **One versioned facade** `/api/v1/automation` over the existing services (no second order path, no new
   infrastructure). Scans reuse `studio_scan_runs` as jobs; risk assessment runs the real `risk.check` in a rolled-back
   transaction; orders go through `oms.ticket`, so risk, setup gates, kill switches, order sending and audit all apply.
2. **Per-application connections** with Bearer keys stored as SHA-256 hashes (shown once, expiry, rotation with grace,
   revocation), granular permissions, resource scope where an empty list grants nothing, rate and job limits, networks.
3. **No LIVE through integrations:** `orders.live_request`, `orders.approve`, `orders.execute`, `orders.modify` are
   UNAVAILABLE and refused server-side; PAPER by default, DEMO only when the connection's environment and permission allow.
4. **Honest data:** snapshots report quality, source, age and missing datasets (no OI, Greeks, option chains or depth
   are collected), and are never silently truncated.
5. **Webhooks** are signed (HMAC-SHA256 over timestamp + body), SSRF-checked, at least once with retries, and sent
   outside database transactions.
6. **Outbound calls to CORE-AI are deferred**; the CORE-AI contract is verified and documented.
7. **Password minimum 2 characters** everywhere (server, screens, setup script), configurable upward with
   `COREI_PASSWORD_MIN_LENGTH` for production.

Status: accepted. Guide: `docs/INTEGRATION_GATEWAY.md`.

## DEC-110 · Platform mode: Development and Production (release 0.66.0, 27 Nov 2026)

Context: the owner uses one installation for two jobs — building the trading platform, and testing it as a user —
and later for real trading. Production rules get in the way of testing; testing freedoms must never reach real money.

Decision (owner, 27 Nov 2026):
1. **One switch, administrator only**, with a reason, audited in the same transaction, alerted (LIVE_CHANGE). Production
   needs the typed word PRODUCTION. Migration 053 starts every installation in **Production**, so deploying changes
   nothing by itself.
2. **Development:** PAPER and DEMO setup gates only warn; LIVE order sending is turned **OFF** on entering Development and
   cannot be switched on (switch, pre-trade check and last check before sending all refuse, `LIVE_OFF_IN_DEVELOPMENT`);
   passwords need 2 characters; test data can be reset; a TEST banner shows on every screen.
3. **"Allow LIVE in Development"** (owner's request "give option open to ON"): administrator, reason, typed word LIVE.
   It only lifts the Development block; LIVE order sending is still turned on separately with all its checks (Risk
   approver, password, readiness policy, four-eyes), and LIVE setup gates keep their levels. Removing the allowance
   turns LIVE order sending off again. The banner says "LIVE allowed — real money possible".
4. **Production:** today's strict gates; LIVE available through its own controls; passwords need 6 characters
   (`COREI_PASSWORD_MIN_LENGTH` if higher); no reset. Returning to Production never turns LIVE on.
5. **Improvised, safety:** LIVE gates are not relaxed in Development (only PAPER/DEMO warn), because "Allow LIVE in
   Development" would otherwise mean real orders with warn-only gates. The configured gate levels are never overwritten:
   Development lowers them only when read.
6. **Improvised, audit:** "reset test data" archives each active paper account with its full history and starts a
   fresh copy (same settings and amount, code `_R2`, `_R3`…); accounts with active runs are skipped and listed.
   Orders, fills and audit rows are never deleted (they are protected and insert-only by design).
7. Existing passwords keep working; the minimum applies when a password is set.

Status: accepted.

## DEC-111 · Settings › Update through a separate root updater (release 0.67.0, 27 Nov 2026)

Context: the owner asked for an Update option in Settings that checks GitHub and installs the latest version, designed
professionally with the controls and safety it needs. Deployment needs root; the workstation runs without root, with a
read-only system and home folder.

Decision: the workstation never runs git, builds or deployments. It checks that an update is safe now (no order in flight
or unknown, fast-forward possible, checks not failed), asks for the password again, a reason, typed UPDATE and every
acknowledgement, audits the request, and leaves a small request file. A fixed, root-owned updater started by systemd
re-checks everything itself, backs up the database, fast-forwards to exactly the latest `main` commit, builds, migrates,
deploys, verifies the running commit and rolls the code back automatically on failure. The design is in `docs/UPDATER.md`.

Status: accepted. The first installation of the updater is by hand (a normal deploy installs it).

## DEC-112 · Team or Single user; flexible configuration (release 0.68.0, 28 Nov 2026)

Context: the owner builds the platform as a developer, runs it as a four-person company, and plans to offer it to retail
traders who work alone. Four-eyes rules that need a different person made a single user's LIVE work impossible (or
possible only through the narrow "sole approver" exception for change requests). The owner also asked to keep options
open: many fields were "Fixed after creation" without need.

Decision:
1. **Operating profile** next to Development/Production (Settings › Platform mode): **Team** (default) keeps every
   "a different person must…" rule; **Single user** lets the one person confirm their own LIVE change requests, LIVE
   deployment activation, LIVE workspace starts, held LIVE orders, loosening LIVE gates and calculation versions — still
   with the password and reason each step asks for, all audited. The "second risk approver" readiness check and setup
   item do not apply to a single user. One rule (`platform_mode.second_person_ok`) is used by all eight places.
   Switching: administrator, reason, typed SOLO; audited and alerted. Team and Single user, Development and Production
   combine freely.
2. **Only four things stay fixed**: a server's platform and environment (a DEMO server never quietly becomes LIVE), an
   account's broker login, and usernames. Codes and symbols (provider, server, account, instrument, group, strategy),
   a server's provider, an account's server (same platform and environment; its own mappings move with it), a mapping's
   server/instrument/scope, a deployment's strategy/instrument/account (while not active) and a plan's account/symbol
   (while not collecting) change **with a reason** in the audit log. A renamed instrument keeps its old symbol as an alias.
3. **Mapping scope by account group** (account → group → server), so many accounts of one type share one mapping.
4. **Plans**: display name; the form sends only plan fields (newer read-only fields broke every save); one-step
   "collect from a broker symbol" creates the instrument and its mapping from the source's details on save.

Status: accepted.

## DEC-113 · Workspace chart: MT5-style, server-side studies (release 0.70.0, 29 Nov 2026)

Owner, 29 Nov 2026: "my workspace: i need graph like mt5, time line, showing multiple indicators, signals, strategies…
build all necessary feature, options, control, settings, configuration". Chosen by the owner: Lightweight Charts,
every capability in the first release, indicators computed on the server.

1. **Library**: `lightweight-charts` 5.3.0 (TradingView, Apache-2.0; one dependency, `fancy-canvas`). Gives MT5-like
   scroll and zoom of the time line, crosshair, price and time axes and panes. Its TradingView logo stays on the chart
   (the licence's attribution).
2. **Same numbers as the strategies**: `GET /api/trading/chart/data` loads bars with `backtest.load_bars` (the runtime's
   bar-source policy, ending at the newest stored bar: market time) and computes every study with
   `signal_library.compute` on closed bars only. Lines that are prices go on the chart; others and the score get panes.
   Indicator lines are display floats; every price, quantity and P&L in events stays an exact decimal string.
3. **What happened on the instrument**: signals, decisions, orders, fills (markers, snapped to their bar) and open
   positions (entry, stop and target lines), from every account or only the chart's, optionally per strategy run.
4. **Layouts**: one to four charts; symbol, timeframe, crosshair and scroll/zoom linked or not; Local or UTC time.
   Drawings: trend line, ray, horizontal and vertical line, rectangle, text; prices kept as decimal text.
5. **Where settings live**: a saved layout's chart is part of the workspace (strict schema, `trading/workspaces.py`);
   a control desk's chart is each operator's own preference (`corei-os-mini.desk-chart.<desk id>`, the same schema),
   never the desk's configuration, so looking at a chart never stages a change on a running desk.
6. Limits show their unit (0.69.4 work folded in): every limit kind has one (`risk.UNITS`), and "account currency"
   shows the account's own currency.
7. AUS200 stays an Index (S&P/ASX 200): no change.

Status: accepted.

## DEC-114 · Strategy library: 100 formulas in one registry built for 1,000+ (release 0.71.0, 30 Nov 2026)

Owner, 29–30 Nov 2026: "build all this strategies in our project under strategy … do not ignore any … if we need to add
another 1000+ strategy it should capable … flexible, adoptable, scalable".

1. **Registry** `trading/strategy_lib`: one decorated function per formula, a file per family, discovered automatically.
   All 100 strategies of the reference list are implemented (12 core + 88 new), each with number, role, markets, data,
   parameters with ranges, equation, value range and reading. See docs/STRATEGY_LIBRARY.md.
2. **One path to every stage**: `signal_library.LIBRARY` feeds the signal board, research, SIGNAL_BLEND strategies,
   backtests, runtime and the workspace chart. `KINDS` stays the 12 core formulas (graph parity, built-in definitions).
3. **Roles**: SIGNAL drives strategies; FILTER gates them (new SIGNAL_BLEND `gates`: enter only while the filter score is
   inside a band); SIZING, PORTFOLIO and STRUCTURE report their outputs.
4. **Data honesty**: 71 formulas run on collected bars and volume (READY). 29 need data not collected yet (option chain,
   OI, rates, funding, depth, macro, universe, second symbols): implemented and tested on supplied data, return None
   without it, refused in strategies with the reason. The chart supplies second/third symbols of the same account.
5. **Contract test** for every registered formula (today's and future): metadata, ranges, determinism, no look-ahead,
   no score without data. A code never changes its maths; a new version gets a new code.
6. **Strategy library screen** (Strategies › Strategy library): workflow strip, filters, details, try-it, add as a
   signal, create a draft strategy (SIGNAL_BLEND version, draft only: backtest and approval as before).
7. Formula graphs exist for the 12 core formulas; the Calculations page keeps listing those (proposal: graphs for the rest).

Status: accepted.

## DEC-115 · Strategy pipeline on the desk: shadow drafts, backtest → approve, readiness (release 0.72.0, 30 Nov 2026)

Owner, 30 Nov 2026: "we need complete workflow: collect data - generate signal using strategy - execute order … build".
The end-to-end audit found the flow complete but disconnected: a library strategy became a draft that could not run
anywhere (not even Observe), and backtest, evidence and approval sat on other screens.

1. **Shadow**: a desk in Observe runs a DRAFT version (unpinned: latest approved, else latest draft). Its decisions are
   recorded with a SHADOW reason, never ordered. Two barriers: deployment readiness allows a draft only on a shadow run
   (paper mode + signal-only hand-off), and `signals.process` / `handoff.execute` refuse to order for any version that is
   not approved, whatever the hand-off says. Paper, Demo and LIVE still need an approved version.
2. **Pipeline on the desk**: `GET /trading/desks/{id}/pipeline` shows each desk strategy's stage, the evidence still unmet
   and the one next step; `POST /trading/desks/{id}/promote` runs BACKTEST (the version's own parameters on the desk's
   collected bars, costs as entered; Trading ops or Risk approver) or APPROVE (the same function as Strategies:
   evidence or a recorded exception where the profile allows; Risk approver; audited). No new tables.
3. **Stage-aware approval was already there** (governance: backtest evidence to approve, paper record before LIVE), so
   the planned migration was not needed; nothing about the evidence profiles changed.
4. **Readiness strip** adds read-only warnings on Paper/Demo/LIVE desks: kill switches scoped to the desk's accounts,
   instruments, strategies or runs; accounts no firm or account limit covers; no active alert channel.

Status: accepted. Not in this release: library-screen buttons for the same steps (the desk path covers the flow),
board signals as strategy inputs, library sizing and stops, the pipeline trace, netting rules (Release 2 of the plan).

## DEC-116 · Trade ideas, multi-timeframe odds and the selection policy (release 0.73.0, 30 Nov 2026)

Owner, 30 Nov 2026: "for eurusd: find trend - its strength - apply multiple strategy, every strategy its rank / strength -
generate buy point, target, stop loss, its possible strength … at execution we need features / options / control what to
pass, which one to pass, when to pass … each time frame telling some trend, all combinations tells future probability".

1. **Trend strength**: `intel.regime.trend_strength` gives a signed −100…+100 per bar and timeframe (EMA20 vs EMA50 sign;
   ADX, efficiency ratio and the EMA gap for size; a third when ±DI disagree). ≥ +25 UP, ≤ −25 DOWN, else FLAT.
2. **Timeframe combinations**: `trading.ideas.mtf` takes the trend state on M15, H1, H4, D1 and the strategy timeframe,
   and from stored history counts how often the current combination was followed by an up or down move over N bars.
   A higher timeframe counts only once its bar has closed (no look-ahead); with too little history no figure is claimed.
3. **Trade idea**: every runtime BUY/SELL carries entry (market or pullback limit), stop (strategy line → recent swing →
   ATR, 0.3–4 ATR away), target (R multiple), reward-to-risk, the strategy's hit rate and average R from a replay of
   its own history with the same rules (per market state when it has enough trades), the timeframe odds and a
   confidence. Prices are Decimals on the tick; rates and R are statistics.
4. **Selection policy** (desk Processing, off by default): minimum strength, hit rate (with a minimum sample),
   reward-to-risk, expected R, timeframe agreement and combination odds; one position per instrument and account;
   entry timing; stop and target method; size scaled by confidence. Only entries are filtered; exits, reductions and
   manual signals always pass; risk still checks every order. Refusals are recorded at the "selection" stage with reasons.
5. **Desk trade-ideas board** (read-only): per instrument the trend per timeframe and the combination odds; per strategy
   its position, strength, plan, odds and verdict, ranked by expected R.
6. Migration 055 (additive): `cfg_deployments.selection`, `tr_signals.idea`.

Status: accepted. Known limits: a pullback limit lives for the day (DAY), not exactly N bars; scorecards and odds are
memoised per process (recomputed after a restart or a new bar); the approve-first hand-off keeps its own order terms
(the idea's stop and target still apply).

## DEC-117 · Audit fixes: a scan you can trust, ideas you can trust, operations (release 0.74.0, 30 Nov 2026)

Owner, 30 Nov 2026: "fix the above issues" — the 13 findings of the 30 Nov project audit, checked against the code.
Owner choice not given; recommended default applied: a desk Test run in Observe includes its shadow drafts, labelled.

| Finding | Decision |
|---|---|
| A01 desk Test run lost the version and feed | The test sends the desk's own pairs (`pairs`: version id, data account, broker symbol); the scanner evaluates exactly those, in any version state, and labels each result PINNED and, for drafts, `version_state`. Studio's own scans keep automatic selection. |
| A02 scanner vs runtime bar closing | The scanner uses the runtime's bar-source policy (`engine.choose`) and the exchange calendar (`bar_end`, `freshness`): a shortened session bar counts at the session close; a closed market (FX weekend, NSE evening) is not "stale". |
| A03 pullback hit rate from another entry | The scorecard replays the configured entry (a pullback limit fills only if reached the same UTC day while the strategy holds; unfilled are counted, never trades) and charges `cost_ticks` in R; each idea names its `score_model`. |
| A04 duplicate webhook on a retried order | Gateway order events carry a stable id per order and event (`transition_id`); a retry queues nothing new (one delivery per webhook × event). |
| A05 n8n example | `C-strategy-scan.json` v2: branches on SUCCEEDED / FAILED or CANCELLED / still running, polls at most 240 times, follows `next_offset`, checks rows against the job's `pairs`. |
| A06 broker vs workspace universe | Research workspace shows broker catalogue size, registered, collected and approved counts, with a link to register more. Nothing is registered automatically. |
| A07 workspace results | Research workspace shows requested / evaluated / signals / no trigger / blocked / errors, the per-group summary (strongest instruments and ties), strength, version, source and bar per pair, "Retry failed pairs", and opens the exact run; desks link to their exact test run. |
| A08 zero expected R ranked below a loss | Numeric sort; only a missing value goes last; code breaks ties. |
| A09 snapshot budget | The size includes coverage and the size fields; `output_bytes` reports UTF-8 bytes beside `output_chars`. |
| A10 phone sign-in overflow | Under 700 px the side bar is a drawer (rail ☰), closed by default; the 640 px minimum width is gone. Desktop layout preference untouched. |
| A11 release identity | VERSION is the one identity (API version reads it; backend package, UI package equal it; a test checks). README and WORKFLOW status updated. |
| A12 approval guidance | The desk plan returns the effective LIVE start rule (`approval`) from Setup › Platform mode; the UI shows it instead of a fixed sentence. |
| A13 commission currencies | TCA converts commission like slippage; what has no rate stays per currency (`commission_unconverted`) and is listed in `missing_fx`; a tie in report currency is broken by code. |

Also: Workspace kinds are named by purpose — Research workspaces (saved layouts, read-only scans) and Deployment desks
(runs and orders); a scope row above the chart says what the chart shows, what the scan covers and the next step, and
"Use <symbol> for the scan" carries the charted instrument into the scan on purpose.

Status: accepted. Not done: a full transactional outbox for every webhook event (only gateway order events have stable
ids); the broker catalogue total is per source as last refreshed; a pullback's "trading day" is the UTC day.


## DEC-118 · Audit follow-up: applicability, reproducibility, screens, restore rehearsal (release 0.75.0, 1 Dec 2026)

Owner, 1 Dec 2026: "build all points that is mentioned in attachment, improvisation is acceptable" — the expanded
0.73.0 audit (screen findings U01–U05 and the items beyond A01–A13).

| Point | Decision |
|---|---|
| Strategy applicability | A strategy may name the instruments it runs on (`applies_to`, migration 056; empty = any). Unknown symbols are refused (422). The desk plan leaves other pairs out with a WARN; the scanner reports them as blocked (APPLICABILITY); a deployment outside the list is blocked at readiness (`STRATEGY_NOT_APPLICABLE`) and an opening signal is refused at selection. Closing signals are never refused. |
| Reproducibility | Every scan result carries `input_fingerprint` (sha256 of the bar times and OHLC it used, 16 hex). Same bars, same fingerprint. |
| U01 scan-first layout | A research workspace saves an `arrangement` (Chart first / Scan first). |
| U02 start labels | Desk buttons say what Start does (Start observing / Start deployments); the research workspace shows whether Start runs the saved revision, with Save beside it. |
| U03/U05 wrapping and phone width | Under 700 px control grids stack, wide tables scroll inside their box, long text wraps. |
| U04 run links survive refresh | Strategy Studio keeps the open run, group and status in the URL. |
| Limits before selection | Desk pickers show "n of at most max" (sources 10, instruments 200, timeframes 10, strategies 100, accounts 20) and stop at the limit. |
| Unmatched search | An instrument search with no match offers the broker catalogue with the query carried over. |
| No approved version | The strategy picker marks "no approved version (draft only)" before any run. |
| Evidence explanation | The research workspace says whether no deployment is selected, no decision exists yet, or the run is blocked (with the reason). |
| V8 restore rehearsal | `scripts/restore-rehearsal.sh` restores the newest backup into a scratch database, compares key-table counts with live, records RPO/RTO in `restore-rehearsals.jsonl` and drops the scratch database. Read-only towards live. |

Status: accepted. Not done: the scorecard is not re-run per fingerprint (the fingerprint identifies inputs; replay stays
the backtest's job); applicability is by registered symbol, not by asset class.

## DEC-119 · Audit follow-up: the step-level gaps (release 0.76.0, 1 Dec 2026)

Owner, 1 Dec 2026: "fix all the issue, do not ignore any issues" — the twelve step-level items left after 0.75.0.

| Item | Decision |
|---|---|
| U03 names, emphasis, focused quote | Long names show in full on hover and focus; the strong (primary) style marks only the next step (Save while there are unsaved changes, Start once saved); a stale quote for the focused instrument is named next to the scope, apart from the all-feeds status. |
| U05 / 4.1.4 accessibility | A visible focus ring on every control; 32 px targets (18 px check boxes) on touch and narrow screens; remaining error texts announced (`role="alert"`). Theme contrast measured: text ≥ 11.4:1, muted ≥ 6.2:1, accent ≥ 6.6:1 against the page background in all five themes. |
| 3.2.1 ranking basis | Studio and research workspaces say strength is strategy-specific, compared within one strategy only, and not a probability; trade ideas rank by expected R. |
| 3.2.3 exact result links | Studio keeps run, group, outcome, page (`offset`) and the open result (`pair` = instrument × strategy) in the URL; refresh and Back reopen it. |
| 6.1.2 unavailable evidence | If block-on-event is on and the calendar cannot be read, the signal is refused with `EVENT_CHECK_UNAVAILABLE` instead of passing as "no events". |
| 6.3.1 key reuse | An integration Idempotency-Key reused for a different order is refused (409 `IDEMPOTENCY_KEY_REUSED`, naming what differs); the same request still returns the first result. |
| 7.1.1 auth diagnostics | Verified distinct codes already in place: `INVALID_CREDENTIAL` / `REVOKED_CREDENTIAL` / `EXPIRED_CREDENTIAL`, `PERMISSION_DENIED` (missing scope), `OUT_OF_SCOPE` (account or instrument); now under test. |
| 7.1.2 large snapshots | Over 50 instruments: 413 `TOO_MANY_INSTRUMENTS` with `detail.batches` (every instrument once, ≤ 50 each, with `batch` {id, index, total}); a batch part is echoed in the snapshot and its record. |
| A04 / 7.3.2 outbox | Every logical webhook event has a stable id (order, signal.created/validated/rejected per signal, job per run). An integration order's event is queued by OMS in the order's transaction; the gateway's later emit is a no-op duplicate. Workstation alerts are notices, not transitions, and keep their own ids. |
| 8.2.4 alert links | Alerts store `refs` (migration 057, additive); order, risk refusal, overfill, four-eyes hold, market-data events, strategy drift, kill switch and stopped scan runs fill them. Alert history shows "Open order / run / deployment / plan". |
| Destinations | Overview, Monitor and the side bar open the exact record a problem names (plan window, scan run); a stopped scan run is now a problem. |
| Secondary paths | Allocation reports its rounding `residual` (parts + residual = total, shown on screen); tests for copy-trade replay (one copy, no copy of a copy), stress listing unpriced positions. Existing tests cover walk-forward, algo pause/resume, reconciliation resolution and point-in-time parity. |

Status: accepted. Not in code (needs the live machine): scale baseline (V3), timed usability (V4), webhook receiver
disconnect (V6), killing a worker on Ubuntu (8.1.3), off-site backup copy and key custody (8.2.3).

## DEC-120 · Every block says what's next (release 0.77.0, 1 Dec 2026)

Owner, 1 Dec 2026: "for user this settings, configuration is complex … every block need to tell what is next option".
The pre-LIVE refusal reached the screen as one joined sentence of rule codes, and its fixes lived on four screens.

| Part | Decision |
|---|---|
| Refusals | No joined error sentences: a refused request's blockers appear in a "What to fix" panel, each in plain words with a Fix-it button to the exact place (any screen; `api()` raises it). |
| Go LIVE checklist | Setup › Order sending opens with the checklist. Risk limits are entered per LIVE account in place (largest order value, daily loss stop, largest position or total exposure); the second-person check is one of two buttons — hold every LIVE order, or a recorded waiver (7/14/30 days, reason, password); an alert channel is added in place. "Turn LIVE on" unlocks last and stays a person's switch. |
| Plain words | Blockers say "daily loss stop", "largest order value", "second-person check"; codes stay in the API (`code`) and the audit log. Same words for the DEMO minimum and Setup gates. |
| Next step everywhere | One "Next:" line with its button on desks (always a way to fix: a screen, or the desk column), research workspaces, Studio runs, strategies (line + column), accounts (Setup › Readiness per account), collection plans (line + column, `next_step` from plan health). |
| Guard | Tests fail if a pre-LIVE blocker has no title, fix or destination, contains a rule code in its words, or a Home problem has no destination. |

Rules are unchanged: limits cannot be waived, LIVE is still refused until met, LIVE is still switched on by a person.
SOLO mode keeps the second-person step (owner choice not given; the safer default kept, as proposed).

## DEC-121 · Execution intelligence and its workspace template (release 0.78.0, 1 Dec 2026)

Owner, 1 Dec 2026: a new workspace template — graphs; market data (broker and instrument); market, signal and strategy
intelligence in detail with multiple selection; and execution intelligence that combines the three into the execution
signal (buy/sell, entry, stop loss, targets, resistance/support) with probability, an editable code space, and a
professional approach benchmarked on leading practice.

**Benchmark (what leading practice does at this step)**

| Reference | What it does well | How | Evidence | COREI: adopt / adapt / leave out |
|---|---|---|---|---|
| QuantConnect LEAN algorithm framework | Separates prediction from combination: alpha models emit insights (direction, magnitude, confidence, period); a portfolio-construction model combines several alphas; risk and execution follow | Fixed module contracts; multi-alpha streams named per model | LEAN docs (Alpha key concepts, Framework overview) | **Adopt** the layering: 3.1–3.3 are the "alphas", 4 is the combining stage, risk/execution stay separate. **Leave out** auto-trading from the combiner. |
| Meta-labeling (López de Prado, AFML ch. 3) | A second stage decides *whether* to act on a direction and how much; triple-barrier outcomes measure it | Primary model → side; secondary → probability → size | AFML; Hudson & Thames; MQL5 series | **Adapt** without a trained model: the recipe is replayed with stop/target/time barriers and its hit rate per side and score band is the probability shown. A trained secondary model is a later option. |
| Institutional alpha/forecast combining (Inside the Black Box; Quantitative Portfolio Management; FactSet, BlackRock, MSCI notes) | Combine many weak, partly independent forecasts rather than trust one | Equal/static weights, IR-based weights, regime-aware ML blends | Cited texts | **Adopt** weighted, majority and unanimous blends and per-group weights now; **planned**: weights from measured IC/IR per instrument. |
| TradingView Pine strategies / MT5 EAs | Trader-editable logic; pivots and S/R levels; SL/TP mapped to structure; multi-timeframe via closed higher bars (no repaint) | Scripting language; `request.security` without look-ahead | Pine docs and public scripts | **Adapt**: the editable formula uses COREI's safe expression language (no eval, look-ahead cannot be written), floor pivots + confirmed swing pivots, higher timeframes only after their bar closes. **Leave out** arbitrary user code on the server. |

**Decision**
- `trading/execution_intel.py`: inputs per bar (mi_trend, mi_regime, mi_htf, mi_vol, si_<code>, st_<code>, group scores),
  fusion (WEIGHTED / MAJORITY / UNANIMOUS / FORMULA), gates (score, agreement, measured hit rate with minimum trades,
  reward:risk), S/R zones, plan (entry, stop, two targets with their sources, on the tick), calibration replay, input
  fingerprint. Read-only: it never sends, sizes or approves.
- Profiles (`ei_profiles`, migration 058) stored with versions, audited, archived not deleted.
- `/api/trading/ei/{catalogue,check,evaluate,profiles}`.
- Workspace template EXECUTION (`template`, `ei` on the workspace): 1 Graphs (plan drawn as lines) · 2 Market data ·
  3.1 Market intelligence (timeframes chosen) · 3.2 Signal intelligence (multi-select, score per timeframe) · 3.3 Strategy
  (multi-select, approved versions) · 4 Execution intelligence (recipe, formula editor with input tokens and Check,
  profiles, Evaluate → decision, contributions, plan, levels, odds, next step).

**Unseen core (hypotheses to validate)**
- The probability is only as good as the history: few trades → flagged "thin" and the band falls back to all trades on
  the side; validate by comparing shown hit rates with paper outcomes over the next 100 decisions.
- Overlap between inputs (e.g. trend strength and an EMA signal) double-counts one view; the contributions table shows
  it, and IC-based weights are the planned fix.
- Replay is gross of costs; add the desk's `cost_ticks` before trusting thin edges.

**Options preserved / next**: bind a profile as a desk's decision gate (through approval, like strategy versions);
weights learned from measured IC; a trained secondary (meta-label) model; costs in the replay.

### DEC-121 addendum · release 0.78.1 (1 Dec 2026)

Owner: "we designed 100+ strategies but I can see only 11". The Execution intelligence template listed only signal
definitions (12 built in) and registered strategies. Now 3.2 and 3.3 also list every strategy-library formula (100):
a SIGNAL formula on collected data can be ticked as a signal (`si_lib_<code>`, its score) or as a strategy
(`st_lib_<code>`, the one-formula blend a desk creates, entry 40 / exit 10) straight away for research; filters,
structure, sizing and portfolio formulas and formulas needing uncollected data are listed with the reason they cannot be
ticked. Desks unchanged: a strategy still runs only through an approved version.

## DEC-122 · Execution open in every workspace template (release 0.79.0, 1 Dec 2026)

Owner, 1 Dec 2026: "in each template we need option open for execution". Each template ended at "open Execution".

| Template | Execution now |
|---|---|
| Execution intelligence | **Execute this plan** (or **Trade it anyway** on WAIT): the ticket is filled from the plan — account, instrument, side, market or limit at the level, stop-loss, take-profit, a reason naming the decision. |
| Research workspace | **Execute** / **Trade by hand** on every scan result (filled from the row), and **Execute focused instrument**. |
| Deployment desks (Custom, Instrument, Scanner, Multi-strategy, Account, Research, Execution) | **Execute by hand** in the desk header, limited to the desk's own accounts and instruments; automatic hand-off is unchanged. The Research desk is labelled "signals; execute by hand". |

One shared inline ticket (`ui/src/ExecutePanel.tsx`) over the existing `POST /api/trading/orders`: paper in one press, a
real order only on a second confirming press (LIVE in red), its own idempotent ticket key, stop-loss/take-profit sent
with real orders only, the result linked to the order, and "Open the full ticket" for routing and time-in-force. Nothing
bypasses the risk check, kill switches, the order-sending switch or the LIVE second-person rule (all server-side).

## DEC-123 · Several environments, confirmation timeframes, the workspace explorer, MT5-style chart (release 0.80.0, 2 Dec 2026)

Owner, 2 Dec 2026: the output fields on screen did not match the guide (e.g. the Approval window); allow several
environments; "why only one timeframe"; the My Workspaces explorer was empty; blank space under the tabs; the chart
should follow MT5.

- **Output fields always on screen.** The hand-off and the Approval window are shown in every environment, disabled
  with the reason ("Observe orders nothing", "used with Ask me to approve"), so the screen and the guide list the
  same fields.
- **Several environments per desk** (`output.environments`, 1–4; `environment` is kept as the highest chosen, so every
  reader of one environment still works, and older settings read as one). Each account runs in the highest chosen
  environment it can: its own DEMO / LIVE when chosen, else Paper, else Observe. Each run carries its environment and
  mode; order sending, setup gates and the LIVE rules are checked per environment used. LIVE stays off unless chosen,
  and all LIVE gates still apply. Shortcut: Resume and the LIVE second-person rule use the desk's highest environment
  (stricter for a Paper run of a desk that also has LIVE).
- **Multi-timeframe, the professional way (as an MT5 EA reads other timeframes).** A strategy runs on its approved
  version's timeframe, because its backtest and paper evidence are for that timeframe; another entry timeframe is
  another version with its own evidence (one deployment per strategy × instrument × account). Per strategy, up to 4
  **confirmation timeframes** (`confirm`) must show the trade's trend (UP for a buy, DOWN for a sell) before an entry;
  a timeframe without enough bars holds the entry back. Checked with the selection policy on or off; exits and
  reductions always pass. Its own timeframe is dropped from the list.
- **Explorer** (side bar, MT5 Navigator): every deployment desk with state, environments, open positions and
  attention; every research / execution-intelligence layout (unsaved ones marked *); search; "+ New" by template. A new
  desk appears at once.
- **Density**: the page title sits in the workspace tab row; tighter gaps; readiness shows one line per warning or
  failure, passed checks fold into a count, the long text on hover; the three columns share one height.
- **Chart**: icon toolbars with tooltips; 10 px in-chart text; markers without labels by default (a toggle; the data
  window has the detail); refused / rejected markers hidden unless asked; prices to the symbol's digits and
  quantities without trailing zeros; quick add of common indicators; a one-line OHLC + indicator legend when the
  data window is off; style, volume, grid and data window as toolbar toggles.

**Not done (proposals):** an MT5-style bottom Toolbox (Trade / History / Journal) docked under the chart; one-click
trading from the chart; dragging SL/TP lines; running one strategy on two entry timeframes at once (needs one
deployment per timeframe: a schema change).

## DEC-124 · MT5-style workspace: chart first, pickers, one visual scale (release 0.81.0, 2 Dec 2026)

Owner, 2 Dec 2026 (with an MT5 screenshot): chart first, so whatever happens is seen at once; the chart's icons,
sections and dropdowns need professional work; spacing and proportion should be as clear as MT5; the "More" menu was
misaligned; Input and Output were short beside Processing; lists that work for 6–10 items break at 50–100+; some icons
were too small to read; a trader works 10–12 hours a day in this window.

- **Chart first** on every desk (under the header and the one-line readiness); settings, pipeline and results below.
- **Chart**: one SVG icon set (16 px, same weight); one toolbar row per chart window — symbol, periods M1–D1, chart
  type, zoom in / out, fit, scroll to newest, Indicators, Trades (dropdown), drawing tools, objects (dropdown), labels,
  data window, volumes, grid, One-Click Trading, maximize / restore; chart window tabs under a multi-chart layout;
  layouts, link (dropdown), time zone and height in the Charts bar.
- **Indicators** in a movable window: search across all formulas, families as groups, quick add of the common ones,
  and the applied list with parameters, colour, lines / score and remove.
- **One-Click Trading panel** (SELL bid · lots · BUY ask, as MT5). Shortcut by design: a press opens the order ticket
  pre-filled (symbol, account, side, lots) in a window; the ticket still asks to confirm, and the server still runs
  the risk check, kill switches, order-sending switch and LIVE rules. Nothing is sent from the chart itself.
- **Pickers** (`ui/src/Pickers.tsx`): chosen items stay on the page as removable chips; "Choose…" opens a dropdown
  (≤ 15 items) or a movable floating window (more) with search, groups, All / Chosen / Not chosen, Tick shown / Clear,
  the limit and counts. Used for data sources, instruments (grouped by asset class), accounts, strategies (only the
  chosen ones are listed on the desk, with version and confirmation) and the chart's strategy filter.
- **Desk layout**: column widths 1 : 1.55 : 1 (Processing wider), column title bars, "More" as a right-aligned menu,
  the stop policy across the row.
- **Visual system** (`ui/src/visual.css`, loaded last): 4 px spacing grid, 24 px controls, 16 px icons, one radius,
  segmented buttons, badges, dropdown and window styles, thin scrollbars, tabular figures, a clear focus ring.

**Not done (proposals):** one global MT5 toolbar acting on the active chart (today each chart window has its own row);
an MT5 bottom Toolbox (Trade / History / Journal) docked under the chart; Market Watch drag-to-chart; applying the
visual system screen by screen across Setup, Strategy Studio and the stages.

## DEC-125 · Desk decision engine, AI analyst, route to execution, pinned price sources (release 0.82.0, 2 Dec 2026)

Owner, 2 Dec 2026: Processing ignored market intelligence and signal intelligence ("then what is the use of building
them?"); the decision-making part — collecting the intelligence for chosen instruments from chosen brokers and
processing it into a trading decision — was missing; it needs a hard-coded part and an AI part, with a choice of which
goes to execution. Input needs an instrument tied to a particular broker. Signals & trades on the chart should be a
window like Indicators.

How institutional desks do it (and what we adopt): the decision is layered — data → alpha (signals, strategies,
market state) → a written combination rule → independent challenge → risk → execution — and every decision keeps its
evidence (model-risk practice: a model is validated before it originates trades, monitored, and can be switched off;
an AI/LLM is used as an analyst under human-set rules, never as the risk authority).

- **Processing is a pipeline** with six steps: Strategies → Intelligence → Engine → AI analyst → Route → Sizing &
  selection, each showing its current setting.
- **Intelligence** (what the decision reads, per instrument, on its own price source, closed bars only): market
  intelligence (regime, trend, volatility; higher timeframes), signal intelligence (any of the 100 strategy-library
  formulas, chosen in a floating window), strategy intelligence (the desk's strategies as inputs).
- **Engine (hard-coded, deterministic)** = the execution-intelligence recipe (`execution_intel.Profile`): weighted /
  majority / unanimous / formula (safe expression language), gates (|score|, agreement, measured hit rate on enough
  replayed trades, reward : risk), trade plan (entry, stop, targets). Same bars → same decision.
- **AI analyst (optional)**: the evidence the desk chooses (market, signals, strategies, engine decision, levels, plan,
  odds, bars) as JSON to the model the server owner configured; a strict JSON answer (decision, confidence, rationale,
  risks, invalidation) or it counts as no answer. Role: Off / Advise (recorded, never blocks) / Confirm (must agree at
  the confidence) / Veto (may only block an opposite call at the confidence); on failure: hold or go on.
  Configuration is server-only, in `/etc/corei-os-mini/workstation.env`: `COREI_AI_PROVIDER` (anthropic | openai —
  OpenAI-compatible endpoints), `COREI_AI_MODEL`, `COREI_AI_KEY_FILE` (a file outside the repository; or
  `COREI_AI_KEY`), optional `COREI_AI_URL`, `COREI_AI_TIMEOUT` (seconds, default 20). The key is never sent to the
  browser, logged, stored or put in a packet.
- **Route (what may send an entry to execution)**: Strategy signals (engine and AI recorded as a shadow), Strategy +
  engine, Strategy + engine + AI. Exits and reductions always pass; risk limits, kill switches, order-sending switches
  and LIVE rules apply after, unchanged. **The engine as an originator**: "Make the engine a strategy" creates a
  draft SIGNAL_BLEND strategy of the engine's signals, which must be backtested and approved like any strategy.
- **Decision log** `tr_decisions` (migration 059, append-only by trigger): every run-time gate and every AI answer on
  the board, with the engine summary, the AI answer (provider, model, packet hash, latency), outcome and reasons. A
  replay reads the record; the AI is never asked again for the same decision.
- **Decision board** (floating window): per instrument — source (pinned 📌), market state, group scores, engine
  decision / score / agreement, measured odds, plan, the AI answer, whether a BUY / SELL entry would pass now; detail
  per row; the log. "Ask the AI analyst" asks up to 10 instruments a press (cost bound) and records each answer.
- **Price source per instrument**: any chosen source (first that carries it) or pinned to one connection, with no
  fall-back; the plan says which instruments are pinned and warns when a pinned source lacks the symbol.
- **Output** in three titled sections (where it runs; how a decision is handled; accounts and orders).
- **Chart**: Signals & trades in a floating window like Indicators (marker kinds with counts, options, strategies).

Shortcuts (recorded): the run-time AI call happens inside the signal's transaction with the configured timeout;
Resume / second-person rules unchanged; the engine runs on its own decision timeframe, not each strategy's.
**Not done (proposals):** AI answers cached per bar across desks; an AI "shadow scorecard" (hit rate of its calls vs
the engine's) before it may confirm; Market Watch-style instrument browser per broker in Input.

## DEC-126 · End-to-end desk: every stage's output joined, stage outputs in Processing, decision program, simulated strategies (release 0.83.0, 2 Dec 2026)

Owner, 2 Dec 2026: the end-to-end flow is missing — each stage has its own screen, but My Workspaces must gather every
stage's output for processing and execution; the Signal intelligence output is missing from Processing; combining
market, signal and strategy intelligence needs real programming (write / edit); the chart's Signals & trades shows
only a few strategies and does not change when others are chosen; zoom out and fix the broken flow.

**Architecture review (zoomed out).** Findings, each with what this release does:
1. *No joined view of the stages per desk* (a desk could not show where a trade stopped). → `trading/desk_flow.py`, one
   read model across all eight stages for the desk's own instruments (on the source each uses), accounts and runs:
   feed state and quote; market regime per timeframe (intel_snapshot); each Signal-intelligence score (sig_live);
   strategy runs and their last signal; decision log; risk approvals / rejections and kill switches in scope; orders by
   state (UNKNOWN highlighted); positions, realised P&L, open reconciliation breaks. The desk shows it as a flow strip
   (status per stage, click opens the stage) and an instrument × stage window.
2. *Processing read the stages' inputs, not their outputs.* The engine could already read Signal-intelligence
   definitions (`signals`), but the desk only offered library formulas. → The Intelligence step now offers both
   (live signals from the Signal intelligence stage and library formulas) and shows, per instrument, what each stage
   says now: feed, market regime and by-timeframe trend, every signal's live score, strategies' last signal.
3. *Combination was fixed recipes or one expression.* → A **decision program** (method PROGRAM): named steps one per
   line, comments, look-back on any step, functions and conditions of the safe expression language, required `score`
   and optional `allow_buy` / `allow_sell` gates. Editor with line numbers, templates, the inputs to insert, a Check
   (`POST /api/trading/desks/check-program`) that names the wrong line, and the steps' values shown on the Decision
   board. Sandboxed: no code execution, no look-ahead, deterministic on closed bars.
4. *The chart showed only the runs that exist on the instrument* (a handful), so choosing another strategy changed
   nothing when it had no events in view. → Each run now shows its signals / fills in the loaded bars; and **any
   strategy** (up to 20) can be simulated on the chart's bars (approved version, else the newest, on its own
   timeframe, marks placed on the bar that holds them) — Strategy Tester visual mode. Nothing is stored or sent.
5. *Desk layout*: Processing (the heaviest part) now spans the full width under Input and Output (three columns only
   on very wide screens); Output in titled sections; checkbox rows aligned.

How institutions run this (and what we follow): a desk "blotter / cockpit" joins market data, analytics, signals,
the decision layer, pre-trade risk, OMS and post-trade for its own book, with drill-down to each system of record; the
decision layer is versioned code under model governance, testable on history and explainable per decision.

**Still open (proposals, not built):** an MT5-style bottom Toolbox (Trade / History / Journal) docked in the desk;
program versioning with diff / approval (today the program is versioned with the desk settings); a per-strategy
"Strategy Tester" panel on the chart (metrics of the simulated strategy); alerting when a flow stage turns red.

## DEC-127 · The desk becomes a one-screen terminal (release 0.84.0, 2 Dec 2026)

Owner, 2 Dec 2026: "this is so messy … check what I am asking and why the wrong build". Root cause (admitted): each
request was built as added sections on one page; nothing was moved, so the desk grew into a ~3,100 px form (header,
status, flow strip, chart, 1,580 px of settings, pipeline, ideas, today, results) and, on narrow windows, Output was
shown before Processing. The requirement was an MT5-style terminal: one fixed screen, settings in a window.

- **One screen, no page scroll** (≥ 640 px tall, ≥ 1100 px wide; smaller screens stack and scroll): desk bar (state,
  Save, Validate, Test run, Pause / Resume / Stop, Settings, Board, Execute by hand, More) · one-line readiness · the
  eight-stage flow strip · **Market Watch | chart | Decision panel** · **Toolbox**.
- **Market Watch** (left): the desk's instruments — feed state, bid / ask, market regime, mean signal score, open
  position; a click selects the instrument for the chart (its own price source) and the Decision panel.
- **Decision panel** (right): for the selected instrument — market intelligence (regime, by-timeframe trend), every
  live signal score as a bar, strategies' last signal, the engine's decision (score, groups, gates, program steps),
  plan and measured odds, the AI analyst (ask once, recorded), whether a BUY / SELL entry passes now, and Sell… /
  Buy… that open the confirming ticket (risk-checked; nothing sent from the panel).
- **Toolbox** (bottom, MT5): Positions · Orders · Signals · Decisions · Decision log · Flow (instrument × stage) ·
  Runs · Pipeline · Ideas · Log, with today's counts at the right.
- **Desk settings window** (MT5 Options style): left list Input · Strategies · Intelligence · Engine · AI analyst ·
  Route · Sizing & selection · Output with each one's current value, one section at a time, Save / Validate in the
  window; readiness "Next step" opens the right section. Start / Stop / Review float at the right; Execute by hand
  opens in a window.
- Nothing from 0.80–0.83 was removed: every setting, the engine / program / AI / route, pinned sources, flow, board,
  chart features remain — moved into this layout.

## DEC-128 · Desk layout restored; Processing rebuilt as a step list (release 0.85.0, 2 Dec 2026)

Owner, 2 Dec 2026: "you completely took the concept wrong — I need the processing part professionally, but you
completely changed the layout." DEC-127 (one-screen terminal) is withdrawn: the desk is back to chart, then
**Input | Processing | Output side by side** (1 : 1.2 : 1), the flow strip, pipeline, ideas and results below.

Processing is rebuilt inside its column, in the order a decision is made:
1 Strategies · 2 Market intelligence · 3 Signal intelligence · 4 Decision engine · 5 AI analyst · 6 Route to execution ·
7 Sizing & selection. Each step is one card: its setting in one line and **its live result** (market regime per
instrument, mean signal score per instrument, chosen strategies and today's signals, the last engine decision per
instrument, the analyst's status, the route as a chain, sizing). "Edit…" opens the step in a floating window (as
Indicators), with ← / → to the neighbouring steps; the Decision board button sits under the list. Market and signal
intelligence each show their own outputs per instrument in their window. The instrument chooser shows which brokers
carry each instrument; Price source per instrument picks any broker or one in particular. Results gain "Decision log"
and "Flow" tabs. Windows are centred without a CSS transform, so a chooser opened inside a step window stays on screen.
The terminal panes (Market Watch, Decision panel, Toolbox, settings window) are removed.

## DEC-129 · Desk audit fixes: one process order, one place per setting, one window level (release 0.86.0, 2 Dec 2026)

Owner audit of 0.85 on the live site (26 points): wrong process order, settings in two or three places, windows inside
windows, unclear or contradictory information, misalignment and bugs. Fixed as follows.

- **Order.** Processing follows the platform's stage order: 1 Market intelligence · 2 Signal intelligence · 3 Strategies ·
  4 Decision engine · 5 AI check · 6 Trade plan & size. The step window has tabs for every step and ← / → to its neighbours.
- **One place per setting.** Stop, entry and target exist only in step 6; `applyPlan` writes them to the engine's plan, the
  order's protective stop / target, the strategy-entry filter and Risk % sizing. The quality gates (hit rate, trades
  measured, reward : risk, horizon) are one set in step 4, written to the engine and the entry filter. On opening a desk whose
  saved values disagree, the values the orders used are kept everywhere and the desk asks to be saved. "Which decision goes
  on" (strategy / + engine / + AI) moved to Output › What happens to a decision, beside the hand-off.
- **Nothing that cannot work.** Engine inputs are counted; empty groups are shown in red on the card and in the step, and
  their weights are disabled. AI roles other than Off, and the "+ AI" route, are disabled while the analyst is not set up.
  "No stop loss" is flagged. The trades-measured gate is active only with a minimum hit rate (as the engine applies it); the
  board marks odds on fewer trades than the minimum.
- **Information.** Counts say what they count (engine reads N of M live signals; signals today across all runs; signals in
  the bars shown). Every board evaluation is logged (INFO, once per desk, instrument and inputs). Sources and accounts show
  their names; plain words replace variable names and formulas. The chart uses the platform's time zone. The instrument note
  lists only the desk's chosen sources. The account hint says where orders really go and why.
- **Windows.** One level only: choosers open in place inside a window; windows sit at a fixed place and size over a dimmed
  page. The Strategy pipeline sits in step 3. Decisions and the engine / AI log share one Results tab; Flow is a tab.
- **Layout and chart.** No sideways scroll (tables scroll inside their box); labels above inputs on one line; hints wrap.
  Strategies are filtered to the desk's instruments (`applies_to`); confirmation offers only higher timeframes. Chart markers
  show the runs on the chart's timeframe by default, hide refused / rejected orders, and drop labels when more than 60 would
  overlap; the explorer and top bar never cut text mid-word.

## DEC-130 · Decision indicator on the chart; live Processing (release 0.87.0, 2 Dec 2026)

Owner, 2 Dec 2026: "every time drawing lines manually is impractical, so I need an indicator to do this work dynamically";
"Processing shows static results, but everything is dynamic." Decided:

- **Decision indicator** (chart toolbar › Decision). `decision_trace.trace()` replays the desk's decision recipe on every
  closed bar of the chart's source (or the recipe's own timeframe), one position at a time, with the same `plan()` the
  Decision board uses (levels and pivots from bars up to the entry only). Each entry is drawn by the indicator: risk box
  (entry → stop), reward box (entry → target 2), entry and T1 lines, side/score/R:R label, outcome at the end (✓ T2, ✗ SL,
  ⌛ expired, R multiple). The current plan sits on the price axis; the forming bar's plan is drawn dashed as provisional.
  Optional score pane. Replayed gates: score, agreement, reward-to-risk, program gates; the measured-odds gate and the AI
  apply live only (stated in the window). Nothing is recorded or sent. `POST /api/trading/decision/trace`.
- **Live Processing.** `POST /desks/{id}/flow/stream` pushes the desk flow as server-sent events (every 1–300 s, 15 min per
  connection, `X-Accel-Buffering: no`). The flow gains `engine_now` per instrument: confirmed (last closed bar) and
  provisional (forming bar from M1 bars; shown only, never ordered). Processing has Live / 1 s / 5 s / Bar close / Pause,
  "as of" time and age with a late warning, a flash on cards whose values changed, a trend line per card, and confirmed vs
  provisional engine chips. When a stream cannot open or delivers nothing (a buffering proxy), the screen polls at the same
  rate and says "polling". No new infrastructure (FastAPI streaming only).

## DEC-131 · Indian F&O foundation, Option chain and option chain intelligence (release 0.88.0, 2 Dec 2026)

Owner, 2 Dec 2026: "for Indian market option chain is very important … building intelligence here is most important";
"consider all world top platforms". Decided:

- **Rules are dated data** (`fno_rules`, migration 060): lot size, expiry weekday, freeze quantity, strike step, tick, each
  with an effective date and source; seeded only with verified facts (NIFTY/BANKNIFTY/FINNIFTY/MIDCPNIFTY/NIFTYNXT50 lots
  across the January 2026 revision; NSE weekly expiry Thursday → Tuesday and BSE Tuesday → Thursday from 1 Sep 2025).
  Freeze limits change often, so none are seeded: they come from the broker contract master (`fno_contracts`, synced per
  underlying) or a rule a risk approver adds (audited, duplicates refused). The contract master wins over a rule.
- **Chain reads are stored append-only** (`oc_snapshots`, trigger refuses UPDATE/DELETE) from Upstox `/v2/option/chain`,
  throttled by max age; prices kept as the broker sent them. COREI computes its own IV and greeks (Black-76 on the
  parity forward) as analytics (float) and flags a broker IV more than 2 points away. An empty chain is an error, not data.
- **Option chain intelligence** (`fno.oc_intel`): PCR (all / near / volume), walls, max pain, ATM IV, IV rank and
  percentile, realised vol, VRP, straddle range, 1 SD move, 25-delta risk reversal, gamma by strike with a stated sign
  convention (NAIVE, or PARTICIPANTS from the uploaded NSE participant-wise OI), gamma flip, build-ups between reads,
  unusual volume, a −100…+100 score from components, agreement, confidence = quality × agreement, a regime label with
  pin risk, and a report card replayed from stored reads.
- **Engine input `oc_score`** (Profile `use_oc`, `weight_oc`): each bar takes the newest read made by its end, never a
  later one; off by default. Processing shows the OC score per underlying; charts draw walls, flip, max pain and range
  (not on an option contract's own chart).
- **Pre-trade F&O guards in `risk.check`**: whole lots, freeze quantity (refused with the number of orders needed; COREI
  does not slice because one order maps to one broker id), new positions after 15:00 IST on expiry day, ELM note on short
  options on expiry day. Reducing orders are never blocked by these guards.
- **Option chain screen** (new rail entry): chain with chosen columns and strikes, OI bars, build-up tags, ATM/ITM marks,
  levels on strikes, order check from any strike (preview only), intelligence, charts and history, participant upload,
  rules and contracts, calculations.
- Not built (stated): Upstox V3 WebSocket stream, VIX feed, order slicing, FutEq (delta) limits, 10 OPS throttle,
  static-IP/Algo-ID readiness, F&O ban list, options paper simulator, point-in-time options backtests.

## DEC-132 · Strategy builder, term structure, India VIX, per-indicator report cards (release 0.89.0, 2 Dec 2026)

Owner, 2 Dec 2026: "proceed to next build". From the 0.89 plan row:

- **Strategy builder** (Option chain › Strategy builder; `POST /api/oc/payoff`, `fno.payoff`). Legs from templates
  (straddles, strangle, vertical spreads, iron condor around ATM), added by hand, or from any strike in the chain. Exact
  (Decimal): expiry P&L, breakevens (exact interpolation between strikes), max profit / loss or "unlimited", net premium.
  Model (labelled): the curve at a chosen date and IV shift (Black-76 per leg), probability of profit (lognormal around the
  forward with the ATM IV), position greeks, 1σ/2σ cone. Nothing is stored or sent; margin is not computed (stated).
- **Term structure** (`GET /api/oc/term`): newest read of each live expiry side by side (ATM IV, straddle, 1 SD, PCR, max
  pain, walls, score); "Read the next 6 expiries" with a broker account.
- **India VIX** read with each NIFTY-family chain (Upstox LTP); a missing VIX never stops a read.
- **Report cards per indicator**: PCR direction, pull toward max pain, move inside the straddle, gamma regime held — added to
  walls held and score direction, all replayed from stored reads.
- **Deferred, needs owner decision:** Upstox V3 WebSocket for live chain strikes. Its feed is protobuf-encoded, so it needs a
  protobuf dependency (or a hand-written decoder) and a long-running reader process beside the collector. Proposed for 0.90
  once approved.

## DEC-134 · Option chain reachable on the public shell; route guard made real (release 0.89.1, 2 Dec 2026)

Owner check of the live Option chain screen: every panel said "Request failed (HTTP 403)". Cause: `/api/oc/*` was not in
the Caddy `@operational` list, so the public shell answered "Operational API access is not enabled" before COREI saw the
request. The guard test meant to catch this read `app.routes[*].path`; FastAPI's lazily included routers have no `.path`,
so the test saw four prefixes and passed. Fixed: `/api/oc/*` forwarded (participant upload 512 KB, before the 64 KB
operational limit); the test reads the OpenAPI document, asserts it sees more than ten prefixes, and fails on the old file
with `['/api/oc']`. Errors that are not JSON now show their own words. The Option chain screen has one selection bar for
all its panels (it was repeated in each) and offers "Sync contracts now" when an underlying has no contracts yet.


**0.90.1 (2 Dec 2026):** merges the 0.90.0 audit remediation (DEC-133, branch `fix/audit-hardening-090`, built on 0.89.0) with this
0.89.1 fix. Code merged without conflicts; account-scoped observers are refused on `/api/oc/*` like every other route that
does not enforce account grants (test added in `test_users.py`).

## DEC-133 · End-to-end audit remediation (release 0.90.0)

Source scope is the recorded 0.80.0 audit, rechecked against the 0.83.0 workstation. The release keeps manual, automated, research, multi-environment, provider and expert workbench routes. It adds account-scoped observer access without migrating existing platform-wide operators into an unknown scope. Account administration, routing and enterprise trading authority remain separate from that observer role.

Evidence for a trade should join the evaluated inputs and plan, actual submitted terms, authority decision, broker state and resulting financial records. The audit changes preserve this evidence where the source is available and show when broker coverage, calibration or replay is incomplete. Live controls still depend on existing operator and risk authorization. Independent broker, regulatory and operational qualifications remain release decisions with their own evidence.

The [audit remediation register](GAP_REGISTER.md#release-0900--end-to-end-audit-remediation) lists all 20 items, the implemented changes and evidence still required in the target environment.

## DEC-135 · Options desk (India), broker-agnostic F&O providers, exchange expiry calendar, scheduled chain reads (release 0.91.0, 2 Dec 2026)

Owner, 2 Dec 2026: "build my workspace specially for option chain … similar to custom 1 but specialised for Indian option
trading"; "Indian market expiries for NSE/BSE, NIFTY, SENSEX etc are predefined, we need to follow this"; "in future we add
other brokers like Zerodha, Angel One … our current build must be flexible, adaptable, scalable". Decided:

- **Options desk** — a My Workspaces template (`OPTIONS`), settings in `processing.options` (`fno.options_engine.Settings`,
  every field with a safe default). Processing steps: data → option-chain intelligence → volatility view (IV rank, IV −
  realised, gamma regime; two votes needed) → direction (OC score, desk engine or both) → structure (matrix; defined risk
  only by default; naked selling needs it switched off and is still refused while sizing is by max loss) → strikes (ATM ±
  steps, delta, premium, OI wall; wing width) → plan and size (lots = ⌊budget ÷ exact per-lot expiry max loss⌋, capped) with
  stop / target / time exits and named gates (data quality, read age, opening minutes, no entry after, days to expiry,
  report-card rate). Same read + same settings → same plan. The decision uses the read's time; only the read-age gate uses
  the clock.
- **Plans are evidence**, recorded append-only (`oc_plans`) with the chain read they used. Sending options baskets (option
  instruments from the contract master, buy legs first, freeze/margin checks, leg-failure rule) is the next release.
- **Exchange expiry calendar** (`fno.calendar`): weekly series by date (`WEEKLY_SERIES`: NIFTY and SENSEX only since 20 Nov
  2024), NSE weekly Tuesday / BSE Thursday, monthly last Tuesday / last Thursday, a holiday (stored exchange HOLIDAY events)
  moves an expiry to the previous trading day. Expiry rules (nearest, current/next week, current/next month, at least n days)
  resolve on the broker's listed contracts first; the calendar is the fall-back and every difference is reported.
- **Providers** (`fno.providers`): one interface for chain, contracts and quotes; Upstox built; Zerodha, Angel One, Dhan,
  Fyers, ICICI Breeze and Kotak Neo declared with capabilities and refused plainly (no fall-back to another broker). The
  account's broker is found from its connection's API host.
- **Scheduled reads** (`oc_watch`, `fno.scheduler.Reader` inside the collector): during the segment's market hours, each
  watch reads at its interval (≥ 15 s), resolves its expiry rule each time, records last result/error. The Option chain
  screen now refreshes from stored reads; the broker is asked only on "Read now" (before: every open screen read every 30 s).
- **Futures basis and India VIX** read with the chain (provider LTP). Strikes are written as the exchange writes them
  (25050, not 25050.0). **Retention**: per-strike rows older than 30 days are emptied nightly (metrics, intelligence and any
  read a plan used are kept); the table trigger allows only that change. **Intraday series** (`/api/oc/intraday`): spot,
  future, ATM straddle, PCR, max pain, walls and chosen strikes' OI per stored read.
- Not built (stated): order sending for option baskets, slicing, broker margin, delta-based exposure limits, the V3 stream,
  options paper simulator, options backtests. SENSEX 50's Upstox index key is not yet verified against a live call.


## DEC-136 · The Options desk is the full desk plus an F&O layer (release 0.92.0, 2 Dec 2026)
- Context: in 0.91.0 the Options desk (India) replaced the desk with its own three columns, so it had no data sources,
  instruments, timeframes, market or signal intelligence, strategies, decision engine, AI check, trade plan, environments,
  hand-off or accounts. The owner asked for the same Input / Processing / Output as the other templates, with F&O added as
  an extra layer and no older intelligence dropped.
- Decision: template OPTIONS renders the standard desk (`DeskControl.Desk`). `OptionsDesk.tsx` now supplies blocks that the
  desk places in its own columns: Input gains underlyings, expiry rule, calendar check, scheduled reads and providers;
  Processing keeps steps 1–6 and adds 7 Option chain intelligence (chain read, volatility view, direction) and 8 Options
  structure & size (structures, strikes, size, exits, gates), opened in the same step window; Output keeps where it runs,
  hand-off and accounts, and adds 4 F&O plan (legs, payoff numbers, record, open in builder, recorded plans). An F&O strip
  (underlyings, spot, future/basis, expiry, decision, intraday chart) sits under the desk chart.
- The older layers feed the new one: direction defaults to BOTH (option chain score averaged with the desk engine's
  confirmed score for the row whose option chain is that underlying); with no engine score it falls back to the chain.
- One Save writes the whole desk config (template, options included); the separate options save is removed.
- Unchanged: no order is sent from an F&O plan; backend unchanged (no migration).

## DEC-137 · F&O screens run on exchange time; the Options desk shows its state on the page (release 0.92.1, 3 Dec 2026)
- Context: on the live desk both chart time buttons read "UTC" (the platform zone, Settings › Time & region, is UTC, and the
  second button is always UTC); the F&O intraday chart used the computer's zone; the desk chart opened empty on a new Options
  desk (no desk instrument); steps 7–8 were visible only in pop-up windows; the F&O input sat at the foot of the Input column.
- Decision: F&O screens always show IST (Asia/Kolkata, exchange time) whatever the platform zone: the desk chart (with UTC
  on demand), its bar table, the intraday chart, recorded plans and a live IST clock. `zoneOffsetMin` and `fmtTime` take an
  optional zone; other screens are unchanged. The chart's zone buttons no longer repeat "UTC" when the platform zone is UTC.
- The Options desk chart opens on the first underlying's index (Upstox key, e.g. NSE_INDEX|Nifty 50) when no desk instrument
  has a market-data plan, and says so with a link to Market data when the index is not collected. A saved chart with no symbol
  no longer hides that default.
- A ribbon above the F&O strip: IST clock, exchange session (NSE_FO / BSE_FO with holidays, from the server), PCR, max pain,
  ATM IV, IV rank, VIX, walls, days to expiry, read age — all from the same stored read as the plan (`plan.market`).
- Steps 7–8 are summarised on the page under the processing steps (with links to their settings); the F&O input block is
  first in the Input column.
- Unchanged: no order is sent from an F&O plan; no migration.

## DEC-138 · Contract selector: which call or put to buy, with entry, stop and target on its premium (release 0.93.0, 3 Dec 2026)
- Context: the desk's layers (market and signal intelligence, strategies, engine, option chain score) gave a direction and
  step 8 a structure, but nothing chose the single contract to trade from each contract's own data, and nothing put entry,
  stop and target on the option's premium.
- Decision: `fno.selector` (processing step 9, `POST /api/oc/select`). Side from the desk's direction (bull → calls, bear →
  puts, neutral → nothing to buy). Candidates ATM ± N strikes, filtered on premium band, bid/ask spread, volume, OI and delta
  band; every left-out contract says why. Six scores, weights editable: expected gain (Black-76 repriced at the target index
  level after the horizon, against the price paid), OI flow (the contract's build-up over the reads; the opposite side's
  writers today), premium trend (least-squares slope over the reads of the same IST day), IV value (against ATM IV and IV
  rank), liquidity (spread) and time decay over the horizon. Ranked; the best is planned.
- Levels: index target = target σ over the horizon in the view's direction, capped at the opposite OI wall; index stop =
  stop σ against it; entry = price paid (ask when quoted, else mid); stop and target = the premium repriced at those index
  levels after the horizon, the stop capped at a % of the premium; all rounded to the tick as decimals. Reward/risk gate,
  1R trailing rule, the desk's time exit.
- Sizing: by default the whole premium is the max loss (a gap can jump the stop), within the desk's max loss and max lots;
  sizing on entry − stop is an option. Rich IV (volatility view SELL) holds a buy unless turned off; the desk's gates (data
  quality, read age, time of day, days to expiry, report card) apply.
- Output 4 "Selected contract": levels, size, risk, reward, worst case, trail rule, the contract's premium chart (IST) with
  the levels drawn, Record selection (oc_plans, structure LONG_CALL / LONG_PUT, append-only). Nothing is sent.
- Not in this release: selling single legs (needs margin and risk), streaming premiums (reads are polled), backtests of the
  selector (0.96). Model figures (greeks, repriced premiums) are estimates.

## DEC-139 · Broker flow for the Options desk: daily login state, daily preparation, positions (release 0.94.0, 3 Dec 2026)
- Context: the daily Upstox login (OAuth or TOTP + PIN, ends 03:30 IST), the contract sync and the holiday import existed
  but were separate manual steps; an expired login showed only as failed reads; the desk could not see open option legs.
- Decision: `fno.prep` (migration 067 `fno_prep_runs`: one row per IST day, account and step, the newest attempt kept; each
  sync and import is audited by the function that does it). The option-chain reader checks once a minute: on a weekday after
  08:45 IST, for each Upstox account that reads chains and has a valid login, it syncs the contract master of every
  underlying it reads and imports the exchange holidays (Mondays, or when none are known ahead); a failed step is retried
  after 15 minutes, a done step not repeated. `GET /api/oc/broker` (login VALID / EXPIRING ≤ 1 h / EXPIRED / NONE, minutes left,
  today's steps with errors, contract-master age per underlying, next NSE / BSE holidays); `POST /api/oc/prep/run`.
- A scheduled read with no valid login records `LOGIN_NEEDED: … expired at … IST` and does not call the broker. COREI
  never logs in for the operator: the daily 2FA stays with the account holder (SEBI retail algo framework).
- `fno.positions` + `GET /api/oc/positions` (read-only): Upstox short-term positions, NFO / BFO only, mapped through the
  contract master; P&L computed as sell value − buy value + net quantity × multiplier × last price (exact decimals), the
  broker's own figure beside it and flagged when it differs by more than ₹1 (users report Upstox's pnl field can disagree;
  the endpoint is cached up to a minute).
- UI: the ribbon shows each reading account's login and time left, with Log in when it is not valid; Input gains "Broker
  login and daily preparation" (per account: login, contracts and holidays outcome with errors, Run preparation now;
  contract-master table with listed-today / stale; next holidays); Output 5 "Positions at the broker" (P&L, the selected
  contract marked, a differing broker figure flagged). Nothing is ordered or squared off from here.

## DEC-140 · Options baskets through risk and the order engine, paper first; chart symbols with '|' (release 0.95.0, 3 Dec 2026)
- Context: selections (0.93) and plans were evidence only; the operator placed legs at the broker by hand. On the live
  desk the chart stayed empty: the symbol picker stored "account|symbol" and split it on every '|', so Upstox keys such as
  NSE_INDEX|Nifty 50 were saved as NSE_INDEX, which nothing collects.
- Decision (`fno.orders`, migration 068 `fno_baskets`): a basket is reviewed (`POST /api/oc/basket/preview`) and then
  placed (`POST /api/oc/basket`) — every leg slice through `oms.place` and `risk.check` in one transaction: all pass, or
  nothing is placed (a refusal rolls the basket back). Rules: buy legs first; quantity = lots × lot size; whole-lot slices
  strictly below the freeze quantity; marketable LIMIT IOC at ask + / bid − a buffer of ticks from the read (never a
  market order), rounded to the tick away from the trade; the read must be within the trading quote-age limit; a single
  bought call or put carries the selection's stop and target as the order's protective levels. BROKER mode needs Upstox's
  margin for the whole basket (final margin after benefit) within the available margin and refuses when either cannot be
  read; orders are then sent by the existing dispatcher (account environment, four-eyes, UNKNOWN never resent).
- Each contract becomes a COREI instrument (asset class OPTION, market NSE_FO / BSE_FO, lot, tick, expiry, strike) with
  the account connection's mapping to its Upstox key (audited). Each chain read publishes the bid/ask of registered
  contracts into md_latest, so paper fills, working orders, flatten and protective stops have a price.
- A basket that filled some legs but not others is INCOMPLETE; unwind closes the filled legs through `oms.flatten`
  (bought-back first, risk-checked, idempotent per basket) and refuses while any order's outcome is UNKNOWN.
- Chart: the picker splits on the first '|' only; a desk ignores a saved chart whose symbol no plan collects (falls back
  to the underlying's index); a uniquely cut symbol is repaired.
- Live trading stays off by default: BROKER mode follows each account's own environment and the existing gates.

## DEC-141 · Options desk overview; selector backtest and report card on stored reads (release 0.96.0, 4 Dec 2026)
- Context: the Options desk's parts were spread down three long columns; the trader could not see the index, the chain
  and the decision together. The contract selector (0.93) had no evidence of how its rules would have done.
- Decision (UI): an Options desk opens on an **Overview** — ribbon; index chart | option chain around the money (stored
  read: CE OI with bars, ΔOI, IV, LTP | strike with CW / PW / MP tags | the put side; ATM row and the pick marked) | decision
  card (steps 7–9 now, the selected contract with its levels and basket); baskets and broker positions below. **Full desk**
  (every input, step and output) is one click away; the choice is remembered per desk. Settings links in the card open the
  full desk on that step.
- Decision (backend, `fno.selector_backtest`): `POST /api/oc/selector/backtest` replays the selector with the settings on
  screen over the stored reads of the last N days (nearest expiry at each moment), one position at a time: a read decides
  only from itself and the reads before it; exits are checked from the next read at the stop, target, horizon, the desk's
  time exit or the end of the IST day, filled at the level crossed (the stop when both are crossed between reads).
  `POST /api/oc/selector/report` walks the recorded selections (oc_plans, kind SELECT) the same way. Summary: trades, win
  rate, average and total R, max drawdown in R, P&L at the sized lots, exits by kind, side. Nothing is placed or stored.
- Limits stated on screen: direction comes from the chain only (the engine score is not stored per read); exits only
  at read times; slippage and charges excluded; a sample, not a forecast.

## DEC-142 · Selling single legs; fixed national holidays; collection data check (release 0.97.0, 4 Dec 2026)
- Selling (selector mode BUY / SELL / AUTO; default BUY unchanged): a bull view writes the put, a bear view the call; AUTO
  sells when the volatility view is SELL. The seller receives the bid; scores are mirrored (falling premium, rich IV,
  decay and writers adding count for a sold leg); a separate delta band (default 0.15–0.35). Levels: stop above the entry
  (the premium at the index stop, capped at +60% by default), target below; sized on the stop (the loss has no cap) and the
  worst case is stated as unlimited. A sold leg is HOLD while "defined risk only" (step 8, on by default) is on; Broker
  baskets still need Upstox's margin. Baskets accept stop (above) and target (below) on a single sold leg; the backtest and
  report card walk a sold leg the other way.
- Calendar: the fixed national holidays NSE and BSE close for every year (26 Jan, 1 May, 15 Aug, 2 Oct, 25 Dec) count even
  before the year's list is imported. Found live: NIFTYNXT50's January 2027 monthly resolved to Tue 26 Jan while the broker
  lists Mon 25 Jan. The prep job still imports the exchange list (it looks at imported holidays only).
- Data check in the broker panel: an NSE/BSE index plan collected ALWAYS is flagged (found live: NIFTY 50 bars at 20:10–23:55
  IST from stale after-hours quotes); the fix is the plan's schedule (SESSIONS), the operator's choice in Market data.

## DEC-143 · Professional correctness pass on the options desk: read coverage, session, paper book, exit all, journal, workspace tabs (release 0.98.0, 4 Dec 2026)
- Found live: the desk "NIFTY weekly options" trades NEXT_WEEK (NIFTY 2026-12-15) while its only NIFTY scheduled read is
  CURRENT_WEEK (2026-12-08), so every plan answered 409 "no read" and the whole F&O layer was empty. `GET /api/oc/coverage`
  now resolves the desk's rule per underlying and says NO_EXPIRY / NO_WATCH / NO_READ / STALE (market open, older than
  max(180 s, 4 reads)) / COVERED; a watch covers the desk only when its rule resolves to the same expiry. The desk shows the gap
  and "Schedule and read now" adds a watch with the desk's rule on a logged-in account and runs it once.
- `GET /api/oc/session`: open/closed, closing time or the next open (IST) from the exchange calendar (fixed + imported
  holidays), so the ribbon is right before any read; the calendar's answer wins over a read's stale flag.
- `GET /api/oc/book`: COREI paper books (where baskets fill) as option positions with P&L = realised + unrealised at the last
  mark; broker accounts unchanged (read-only). `POST /api/oc/exit-all`: paper only (409 for broker), typed "EXIT ALL" and a
  reason, short legs bought back first, each close through the order engine and risk (`oms.flatten`), idempotent per
  instrument per minute. Broker exits stay at the broker until the live path is authorised (LIVE off by default).
- `GET /api/oc/journal`: recorded plans and selections (with the selector report's outcome) and baskets, newest first.
- Workspace tabs Overview · Option chain · Contract selector · Orders & positions · Journal · Full desk (Alt+1…6), the ribbon and
  coverage alert on every tab; the chain falls back to the desk's expiry and says why it is empty.

## DEC-144 · Options intelligence and the Options cockpit (release 1.0.0, 4 Dec 2026)
Context: the owner judged the desk "very basic": analytics copied from broker tools, no intelligence that decides or learns
(plan: project doc claude/options-intelligence-and-cockpit-plan-2026-12-04.md). 0.99.0 (research campaigns, migration 069)
was merged from outside this session and is kept unchanged.
- Pipeline (`fno/intelligence.py`), same code for the desk, the scheduler's shadow signals and tests:
  `features` (point in time from the day's stored reads: moves in σ units, slope and R², demeaned intraday realised vol,
  ATM IV / PCR changes, wall migration and distances, gamma, calendar; missing inputs listed) → `regime` (TREND_UP/DOWN,
  RANGE, BREAKOUT_PENDING, VOL_EXPANSION, PIN, MIXED, with confidence, the rule that fired and the playbook) → `forecast`
  (p(up) over the holding horizon, a normal move distribution whose drift matches p and whose width blends implied and
  realised vol by regime, IV direction; each input's contribution) → `ev` (every allowed structure — calls, puts, debit and
  credit spreads, straddle, strangles, condor; naked sells only with "defined risk only" off — valued over a 41-point grid at
  the horizon, entry at the ask/bid, exit at the model less half the spread and slippage ticks, each leg at the IV its own
  mid implies so a no-move scenario returns the market price; EV, probability of profit, exact max loss for defined risk,
  a stress loss for naked legs, position greeks; best EV per rupee at risk, sized to the budget; WAIT with the reason when
  no trade has an edge after costs).
- Costs (`fno/costs.py`): Indian option charges by date — STT on sold premium 0.0625% → 0.1% (1 Oct 2024) → 0.15% (1 Apr
  2026), NSE 0.03503% + IPFT, BSE index ₹3,250/crore, SEBI ₹10/crore, stamp 0.003% buy, GST 18% on brokerage + exchange + SEBI
  + IPFT; brokerage per order is the desk's setting. Decimal throughout.
- Honesty: the forecast is a stated prior (`prior-v1`) capped at 0.35–0.65 until calibrated; the ticket says the values
  rest on the prior and should be traded on paper until the report shows an edge.
- Learning (`fno/signals.py`, migration 070, insert-only): every desk "Record signal" and a SHADOW signal on every scheduled
  read store features, regime, forecast, model and the chosen trade; the first read after the horizon (same IST day, within
  30 min) labels it (up/down, move, the chosen trade's mark). Report: Brier score vs momentum and a coin flip, calibration
  buckets, per regime, hit rate, verdict (NOT_ENOUGH under 100 labels). Isotonic calibration replaces the prior after
  `min_samples` labels (default 200) when "use calibration" is on. Windows use read times, not the machine clock.
- UI: an Options desk opens on the **Cockpit** (Alt+1; the six earlier views stay, Alt+2…7): bar (spot, session, login,
  settings), coverage alert, watchlist (regime, p(up), decision per underlying), chart + chain, signal card (regime and
  playbook, p(up) gauge with the edge lines, calibration state, index range, IV view, reasons, missing inputs, Record
  signal), trade ticket (best three by EV after costs, costs and greeks, size, exit rule, every structure with why not, the
  basket through risk — paper by default), dock (positions, orders, journal, signal report, signal inputs). One settings
  drawer: seven sections, four presets (Intraday buyer, Premium seller, Hedged spreads, Expiry day), modified markers, a
  diff against the saved desk, revert per section; the desk's Save keeps them.
- Not in 1.0.0 (owner decisions in the plan): Upstox V3 stream (protobuf), historical options data for training, ML
  library models, alert channel, LLM explanations, events calendar (the EVENT input is reported missing), more brokers.

## DEC-145 · Live corrections and every owner option kept open: trading time, monthly-only expiries, events, enforced exits, models, history import (release 1.1.0, 4 Dec 2026)
Found on the live 1.0.0 desk (read-only check, 4 Dec 12:15 IST):
- **Volatility in the wrong time unit.** Intraday realised vol was annualised over calendar minutes from 30-second reads:
  NIFTY showed 47.6% realised against 14.9% implied, the regime said VOL_EXPANSION and the optimiser liked long puts. Now:
  realised vol from reads ≥ 5 min apart, annualised over trading minutes (252 × 375); σ of a session horizon and the
  options' time decay over it in the same trading time, so a neutral forecast on a fair chain has no edge (test).
- **"Option chain not showing".** NEXT_WEEK on NIFTYNXT50 (monthly only) picked the January monthly, where nothing
  trades (OI 0, LTP 0, no IV). NEXT_WEEK on a monthly-only index is now the first expiry ≥ 7 days away; a desk can set
  a rule per underlying (`expiry_overrides`); coverage says ILLIQUID when a read has no ATM IV and quality < 50; the
  chain says so instead of a table of zeros.
- The intraday chart drew a flat line from 05:28 IST (reads before the open): only the session is drawn now.
- The "Invalid time value" error (1.0.0 "not checked"): a timeframe with no bar passed null to `toISOString` inside a
  table and took the panel down; all six such places use `utcShort`, which shows "—".
Owner decisions kept open (no option narrowed):
- **Events calendar** (migration 071 `fno_events`, audited): manual rows or CSV from any source; the forecast reads the
  next event; a high/medium event inside the holding horizon gives the EVENT regime and holds new trades unless "trade
  through events" is on.
- **Enforced exits** (`fno/exits.py`, `fno_basket_exits` insert-only): stop, target, trailing (% of the best value)
  and time on a basket's net value (debit: value; credit: cost to close), checked after every chain read from stored
  reads (market time, replayable), all open legs closed once through flatten and risk, a TRADING alert on the existing
  e-mail / Telegram / webhook channels. Paper baskets by default; broker baskets only with enforce_at_broker. Manual
  "Close now"; cancel and re-price working orders from the desk (order engine, reason required).
- **Models** (`fno/models.py`): prior-v1 always; logit-v1 (pure Python, L2) once trained on the desk's minimum labels;
  sklearn-gbm when scikit-learn is installed (reported, not required). Every model scores every signal; the report
  compares them on the same signals; the desk picks one or "auto" (best holdout Brier that beats a coin flip).
- **History** (`fno/history_import.py`): any vendor's per-strike CSV becomes stored reads (never overwriting), with
  shadow signals and labels at once; recording from the scheduler continues. Both paths stay open.
- **Upstox V3 stream**: protobuf stays optional; the provider list says whether it is installed. The stream adapter is
  the next build (not in 1.1.0). **More brokers**: Zerodha, Angel One, Dhan, Fyers, ICICI, Kotak stay declared in the
  provider registry with their capabilities; adapters are later builds behind the same interface.

## DEC-146 · Expiry picked from the exchange's dates; steps 7–9 aligned in their cards (release 1.2.0, 4 Dec 2026)
- Owner: "every date is fixed and predefined — give a dropdown as in other terminals". An expiry can now be one exact
  listed date, `DATE:yyyy-mm-dd`, as well as a rolling rule. Supported in the desk settings (`expiry_rule`,
  `expiry_overrides`), the coverage API and scheduled reads (migration 072 widens `oc_watch.expiry_rule`).
  `calendar.resolve` says when the chosen date has expired or is not listed, rather than silently picking another one.
- `ExpiryPick`: one dropdown per underlying. It lists the broker's listed expiries (or the exchange calendar when none are
  synced), each with weekday, weekly/monthly and days left, plus the rolling rules. It appears in the cockpit bar (for the
  underlying in focus), the settings drawer (every underlying) and the F&O input (every underlying, with the desk default
  rule above). Scheduled reads added from the input use that underlying's own choice.
- Processing: the separate "F&O steps 7–9 now" block (its badge text overflowed its circle; its rows did not line up with
  steps 1–6) is gone from the full desk. Each of steps 7, 8 and 9 shows its live result for the underlying in focus
  inside its own card, at the same indent as steps 1–6. The overview keeps its readout, without the overflowing badge.
- Found while testing after the market closed: an enforced exit whose close was rejected by risk (MARKET_CLOSED) was still
  recorded as an exit, leaving the legs open. Now an exit is recorded only when every open leg has a working or filled
  close; otherwise nothing is recorded and the next read tries again with a new idempotency key (one attempt per read).
  Exits, "Close now" and "Unwind" close only the basket's own filled quantity per contract (`exits.close_leg`).
  `oms.flatten` would have closed another basket's or a strategy's position in the same contract.

## DEC-147 · Every index's expiry at once; weekly and monthly apart; desk indices in the daily contract download (release 1.3.0, 4 Dec 2026)
- Owner, after checking the live 1.2.0 cockpit: the expiry choice was hard to find, it showed only monthly dates, and
  expiries differ by index and exchange. Read-only findings: the cockpit showed one dropdown, for the index in focus.
  That index was NIFTYNXT50, which has monthly expiries only. NIFTY's weeklies were listed, but only after switching
  focus. SENSEX and BANKNIFTY dates came from the exchange calendar because the daily contract download covered only
  indices with a scheduled read.
- The cockpit now has one expiry bar with a dropdown for **every** index of the desk, side by side, each showing what it
  trades now. Each dropdown keeps its own index's dates, never a shared list (NIFTY weekly Tuesday on NSE, SENSEX weekly
  Thursday on BSE, the other indices monthly only, holidays moving a date earlier). Weekly and monthly dates sit in
  separate groups; a group with no dates says so ("none for this index"). A date taken from the exchange calendar is
  marked "calendar" until the broker's contract list confirms it. The watchlist shows each index's expiry.
- Daily preparation (08:45 IST) now downloads contracts for every index an Options desk trades or picks an expiry for
  (saved or staged config), as well as the scheduled reads' indices, for each Upstox account.

## DEC-148 · Amendments pending at the broker; a defined trading day; two approvers to loosen a LIVE limit (release 1.4.0, 4 Dec 2026)
- Owner asked to start building the solution blueprint (claude/solution-blueprint-2026-12-04). This release is Phase 0
  plus the Phase 1 items that need no owner decision: C-05/PS-4 (pending replace), C-25 (trading day) and R6 (second
  approver for LIVE limit changes). Later phases follow in their own releases; owner decisions stay open (section 4 of
  the blueprint).
- **REPLACE_PENDING (FIX OrdStatus E).** Amending a real order records REPLACE_PENDING, with the requested terms in
  `pending_replace`, before the broker is asked. The broker call runs outside any database transaction: the Upstox
  path previously held the order's row lock during the HTTP call. The order keeps its original terms until the broker
  accepts. A refusal, or a request that was never sent, returns it to working on the old terms. With no answer it stays
  REPLACE_PENDING. The background look-up applies the amendment when the broker shows the new price working. Otherwise
  it alerts, and a Risk approver resolves it (`/orders/{id}/resolve-replace`: APPLIED or NOT_APPLIED, with a reason,
  audited). While an amendment is pending, the order cannot be amended or cancelled again. Fills arriving meanwhile
  use the original terms and keep it pending. An order that closes ends the pending amendment. Every working-order
  list (risk, reconciliation, F&O baskets, the updater's in-flight guard, workspace stop) counts the new state.
- **Trading day.** Daily loss counts from a trading-day start chosen in Risk › Trading day (an IANA time zone and a
  local time; default UTC 00:00, as before). For example: Asia/Kolkata 09:15, America/New_York 17:00 for the FX
  rollover, UTC for crypto. Open positions count only their change since that start: unrealised now minus unrealised
  at the start, read from the minute equity record. If no record is usable (none in the last four days, or a fill
  between the record and the start), the old basis applies: all open unrealised. The risk check records which basis
  it used. Strategy and run daily loss use the same day boundary. Runs have no day-start record yet, which is a
  documented shortcut.
- **Four-eyes on loosening a LIVE limit.** While four-eyes on LIVE changes is on, raising, disabling or removing a
  limit that governs a LIVE account becomes a change request for a second Risk approver. That covers firm, strategy and
  instrument limits whenever a LIVE account exists, and account or deployment limits on a LIVE account. Adding or
  tightening a limit applies at once. The single-approver rule of DEC-31 applies unchanged.
- Phase 0: a pull-request template asks for gap IDs, test evidence, the guardrail checklist and "verified / not
  verified".
- Dependency cap: opentelemetry-api 1.46.0, pulled in by FastAPI's built-in telemetry, makes every request fail
  (`get_logger()` signature). CI hit it on this release, and so would any fresh install, including the next server
  update. `opentelemetry-api<1.46` is pinned in backend/pyproject.toml until FastAPI and OpenTelemetry agree again.

## DEC-149 · Who may trade which account; the evidence register; the paper-first gate confirmed (release 1.5.0, 5 Dec 2026)
- Owner: "proceed to next build". This release continues Phase 1 of the solution blueprint and starts its evidence
  spine. Before building, I checked the code for each remaining Phase 1 item:
  - **C-02 (paper-to-live gate)** already exists. Each strategy version's evidence profile requires paper days and
    paper trades (`live_paper_days`, `live_paper_trades`) before it may run on LIVE. The check is in
    `governance.live_evidence_gap`, enforced on deployment activation, setup gates, desk start and workspace
    activation. The register entry was stale and is closed. A LIVE pilot step with size caps, and automatic demotion,
    remain proposals.
  - **G16 (firm-wide reservation)** is not built. Each account's risk check is already serialised. A reservation across
    accounts needs owner decisions first: a reporting currency and a netting policy.
- **Trading accounts (C-24).** A user with a trading role (Trading operations, Risk approver, Administrator) can be
  limited to selected accounts (`cfg_users.trade_account_scope`). The default is every account, which is how things
  worked before 1.5.0. The order engine checks the limit in the order's own transaction on place, amend, cancel,
  release, resolve and resolve-amendment. That covers tickets, baskets, routing, flatten and the API alike. System
  actors (runtime, broker look-ups) are not users and keep their own controls. Changing a person's trading accounts
  ends their sessions. Read-only Observers keep their separate assigned accounts.
- **Evidence register (blueprint R2, Phase 0).** `gov_evidence` records each claim of readiness:
  - the gap IDs it covers;
  - the kind of proof (test, drill, DEMO run, LIVE run, review, screenshot, document) and the environment;
  - where the proof is (a reference, never a secret) and the commit;
  - when it was observed and until when it counts.

  The table is insert-only at the database. A mistaken record is withdrawn by a new record pointing at it. The
  summary per gap ID counts only current records (not expired, not withdrawn), and readiness computed from evidence
  builds on it in a later release. Risk approvers and Administrators record evidence; everyone signed in reads it
  (Setup › Team & alerts › Evidence register).

## DEC-150 · Several agents, one repository: shared rules, checked in CI; sign-offs from evidence (release 1.7.0, 5 Dec 2026)
- Owner: other AI agents change this repository too; versions must stay correct and git must carry the same
  information, so that many agents can work on one project.
- Findings from the git history:
  - The same version was released twice by two agents, and fixed by hand at merge each time: 0.90.0 against
    0.89.1 (merged as 0.90.1), and 1.4.0 against 1.4.0 (merged as 1.4.1).
  - Decision numbers went out of order (DEC-133 after DEC-134).
  - Releases 1.4.1 and 1.4.2 left no decision, gap or changelog record.
  - Commits by the other agent carry the owner's identity (Core Eye Group), so authorship cannot be told apart.
  - There were no release tags.
- Decision:
  - `AGENTS.md` is the single rulebook for every agent and person; `CLAUDE.md` points to it.
  - `CHANGELOG.md` records every release with the agent that built it (backfilled from 1.0.0).
  - Numbers (version, DEC, MW, migration) are taken last, after merging the latest main.
  - CI runs `scripts/release_check.py` on every pull request: one version everywhere and above the base branch; a
    changelog entry naming the agent; unique migration numbers, with new ones above main's; unique DEC and MW IDs.
  - Each merge to main is tagged `v<version>` by a workflow.
  - Commits end with an `Agent:` trailer.
- This release was itself built as 1.6.0 while another agent's PR #75 also claimed 1.6.0. #75 merged first, so
  this release merged main and took 1.7.0, exactly as the rules require.
- Considered and kept out: a lock file or claim registry for version numbers. A claim is stale the moment another
  branch merges, and the CI comparison with the live base branch catches the same collision without extra state.
- The LIVE checklist's provider and operations sign-offs are now read from the evidence register (DEC-149). A
  current REVIEW record for `SIGNOFF-SANDBOX` or `SIGNOFF-OPERATIONS` verifies them, and an expired one shows EXPIRED.
  Test runs and drills do not count as a sign-off.

## DEC-151 · Authoring hands off a saved strategy draft (release 1.7.1, 5 Dec 2026)

- The registry creates a strategy and its supplied first draft in the same transaction. It validates the recipe or approved graph revision before writing and audits both records in the transaction.
- Library formulas keep their selected parameters and timeframe. The Library hands off the saved version ID and carries the preview feed into a direct backtest when one is selected.
- An approved Studio graph can start a new strategy draft or be used in a draft revision of an existing strategy. Creating a strategy from it opens that draft's workflow. Graph approval and strategy version approval apply to their respective records.

## DEC-152 · Phase 1 completed: firm-wide limits, per-exchange order rate, unknown-outcome drills, broker permission (release 1.8.0, 5 Dec 2026)
- Owner: "complete phase 1, do not ignore anything, no partial work." The Phase 1 items left after 1.4.0–1.5.0 were
  G16, S-5.7, S-6.2, S-1.6 (the broker-permission half) and Gate A.
- **G16 firm-wide limits.**
  - The owner decisions the register named (reporting currency, netting policy) stay the owner's. The reporting
    currency is a setting (`tr_settings.firm_currency`, empty until chosen), and firm-wide limits cannot be created
    before it is set.
  - Both netting views are offered as separate limit kinds, so no policy is imposed:
    - `MAX_FIRM_GROSS_EXPOSURE`: Σ|position value| plus the growth working orders could add;
    - `MAX_FIRM_NET_EXPOSURE`: the worst net value per instrument across accounts, max(|N + buys|, |N − sells|).
  - Both are Firm scope only (enforced in the database too).
  - Concurrency: a firm-wide transaction lock (`risk:firm:<book>`) is taken after the account's lock, a single lock
    order, so two orders in different accounts cannot both use the last of a limit. Working orders count as
    reserved until filled, cancelled or expired.
  - The proof is a two-thread race that passes with the lock and fails without it (checked by removing it).
  - A value that cannot be converted to the reporting currency blocks the order.
- **S-5.7 per-exchange order rate.** India's framework counts every place, modify and cancel per exchange in any
  rolling second, with 10 per second as the threshold for separate registration. Each send is recorded in
  `tr_exchange_sends` under a per-(connection, exchange) lock. The limit is the connection's
  `exchange_orders_per_second`, otherwise the adapter's regulatory default (10 for Indian broker APIs, none for
  others). The exchange comes from the broker symbol ('NSE_FO|…' → NSE). The per-connection limiter is unchanged.
  The Upstox `X-Algo-Name` header was already sent (connection setting), and the static-IP rules were already
  enforced (`registered_egress_ip`, DEC-118).
- **S-6.2 drills.** The MT5 bridge's unknown-outcome paths were already covered end to end. Upstox now has the same
  three drills against the real order engine. They exposed a defect: an order found by its tag did not record the
  broker's order ID. The look-up now records it for every adapter.
- **S-1.6 broker permission.** `cfg_account_permissions` holds the broker's latest statement: MT5 book reads give
  TradeAllowed; the Upstox login gives is_active and exchanges. The LIVE pre-trade check refuses an order when the
  statement is missing (UNKNOWN), older than `permission_max_age_hours` (STALE, default 24), negative
  (NOT_TRADING), or lacks the order's segment (SEGMENT). Existing LIVE test fixtures now record a broker
  confirmation; the new rule is what changed, not the tests' intent.
- **Gate A.** The simulator evidence is the automated drills above. The DEMO evidence (10 trading days on the MT5
  DEMO account, an amendment drill on it) needs the owner's terminal and stays open (A-21); record it in the
  evidence register when done.

## DEC-153 · One adapter contract for every provider; MT5 server clock; static IP before orders (release 1.9.0, 5 Dec 2026)
- Owner: complete Phase 2 of the solution blueprint, nothing left out. Phase 2 is split into three releases so each
  merge stays reviewable while another agent works in parallel:
  - 2a (this release): adapter contract, connection clock, static IP;
  - 2b: reference data and the cost engine;
  - 2c: market-data resilience.
- **S-1.1 contract.** `trading/adapters.py` defines Capabilities and five order operations: place, settle, lookup,
  cancel and modify. Failures are exactly brokers.NotSent, Refused or Lost, plus Unsupported for an undeclared
  operation.
  - MT5_BRIDGE and UPSTOX moved their existing code into adapters unchanged. PAPER (internal fills) and FIX_READER
    (market data only) declare capabilities and refuse order operations.
  - The dispatcher, the look-up, the cancel path and the amendment path call `adapters.get(name)`, so a new provider
    is one class.
  - The conformance kit checks success shapes, the three failure kinds, the normalised look-up and capability
    honesty (an order adapter must find an order by its client tag; no amend fields without native amend).
  - The capability matrix is generated (`python -m corei_os_mini.trading.adapters`), and a test fails if the
    document drifts.
  - Considered and kept out: rewriting each adapter's reply interpretation into one generic settle. MT5's
    retcode-by-deal booking is kept in `execution.apply_mt5`, behind the MT5 adapter's settle, to keep behaviour
    identical.
- **S-1.4 clock.** The MT5 Python API returns times on the trade server's clock, and the bridge passed them unzoned,
  so reconciliation stored deals hours off. `posttrade` measures the offset from each book reply (server_time
  against utc_now, to the quarter hour, as the login reader does), records it in
  `cfg_connection_status.server_time_offset_ms`, and converts with the last measured offset when a reply carries no
  clock. Measurement per read follows daylight-saving changes without a rule table, so the configured offset and DST
  rule stay as fallback information.
  - Constraint: per-symbol session hours are not exposed by the MT5 Python API (SymbolInfoSessionTrade is MQL5 only);
    they need the COREI EA (`md/ea`). Market sessions stay from `md/markets.py`.
- **S-1.5 static IP.** `brokers.capability` refuses a LIVE Upstox order route when no registered static IP is
  recorded, or when this server's egress IP (`network.egress_ip`, cached) differs from it or cannot be determined.
  Before this release the mismatch was shown on the account screen but did not stop orders.

## DEC-154 · Reference data and the cost engine (release 1.10.0, 5 Dec 2026)
- Phase 2b of the solution blueprint. Every market (FX, crypto, Indian and other exchanges) needs the same
  questions answered: what the contract was on a day, whether the market is closed, how a corporate action changes
  older prices, and what a fill costs.
- **S-3.1 point-in-time contracts.** A trigger on `cfg_instruments` closes the previous row of
  `ref_instrument_versions` and opens a new one on every change. Existing instruments are backfilled from their
  creation time. `reference.instrument_as_of` reads the contract as it was.
- **Closed days.**
  - `ref_holidays` per market, merged for NSE and BSE with the F&O calendar's imported holidays and the fixed national
    holidays. `reference.is_open` is what the pre-trade check now uses.
  - FX's `is_open` returned before looking at holidays; it now honours them.
  - New sessions: US (NYSE and Nasdaq), LSE and XETRA.
- **Corporate actions.** `ref_corporate_actions` covers splits, bonus issues and consolidations (with ratios) and
  dividends (cash). `reference.price_factor` and `quantity_factor` give the back-adjustment before an ex-date.
- **S-3.2 cost engine.**
  - `ref_fee_schedules` are never edited; a new schedule with a later valid_from replaces one. The most specific
    schedule in force applies: instrument, then asset class on the server, then the server, then the asset class.
  - `costs.fill_cost` covers commission (per lot, bps, minimum), exchange and regulatory fees, stamp duty on buys and
    tax on charges. Indian options on NSE and BSE use `fno.costs` (statutory, dated).
  - `costs.holding_cost` counts each 17:00 New York weekday rollover, three nights on the triple day, plus funding
    per 8 hours and borrowing per day on shorts.
  - Consumers: every risk check records `estimated_costs`. The backtest has a `cost_model` of FLAT (as before) or
    SCHEDULE (engine per fill and per holding period).
  - Paper accounts keep their own explicit per-account costs, because the owner set them per account.
- **Defect found and fixed.** `risk.check` called `markets.market_for(…, platform='')`, so an MT5 FX or metal CFD
  without an explicit market was treated as always open. It now passes the account's platform. Two tests whose copy
  and close orders use the wall clock now fix market hours, as other wall-clock tests already did.

## DEC-155 · Market-data resilience: ranked failover with freeze, collector lease, gap scan, sequenced books (release 1.11.0, 5 Dec 2026)
- Phase 2c of the solution blueprint, the last part of Phase 2.
- **S-2.1.** `md/failover.decide` is a pure rule over N ranked sources.
  - Health is the plan's own quality check minus outliers: with three or more priced sources, a source more than 50
    bp from their median is set aside; with two that disagree, neither can be shown wrong, so the disagreement is
    reported (FEED_DISPUTE).
  - Timing: the active source is left after `SWITCH_AFTER` seconds unhealthy, and a better-ranked one returns only
    after `RESTORE_AFTER` seconds healthy.
  - No healthy source → FEED_FROZEN: `md_feed_state.frozen` is set and the pre-trade check refuses new risk (closing
    orders pass, as with stale prices).
  - Every check records `inputs.feed` (active plan, switch time, frozen) as lineage.
  - It applies to instruments with two or more trading feeds and a primary set to SWITCH; single-feed instruments
    keep the existing stale-price block.
- **S-2.2.** `md_leases` row 'collector': `lease.acquire` takes or renews in one statement (expired-or-mine), so two
  holders cannot hold it at once. The collector supervisor collects only while holding it, and otherwise stops its
  workers and waits on standby. One machine behaves as before.
- **S-2.5.** `md/gaps.scan`, run nightly, compares each active plan's M1 bars with the minutes its market was open
  (sessions, and closed days from DEC-154) and records `md_gaps`. Stretches of 5 minutes or more are queued through
  `queue_gap_backfill`, which now reports whether it queued: one job per plan at a time, and the hold after repeated
  failures still applies.
- **S-2.3 / S-2.4.** `md/stream.Book` is the one sequenced book: snapshot, deltas with sequence numbers, a duplicate
  ignored, a gap or a crossed book marks it broken (no price) until a fresh snapshot. Depth is kept to the adapter's
  declared levels.
- **Constraints (owner decisions, not ignored).**
  - The Upstox V3 market-data WebSocket and crypto WebSocket clients need a WebSocket client library, a new dependency
    that the project rules require the owner to approve, and a live session to qualify against.
  - MT5 depth is not streamed by the MT5 Python API (it needs the COREI MQL5 EA).
  - A second collector needs a second machine.
  - The framework for all three is in place and tested.

## DEC-156 · Three-way reconciliation of cash, fees and fills; performance net of costs (release 1.12.0, 5 Dec 2026)
- Phase 3a of the solution blueprint (S-7.1, S-7.2).
- **Cash (S-7.1).** The broker's balance is compared with a ledger COREI can explain:
  - `pt_cash_anchors`: the first broker read sets the anchor from the broker balance; a person can re-anchor on a
    verified balance (statement) with a reason, audited with before and after.
  - expected balance = anchor + every broker deal since (profit + commission + swap + fee, trades and money rows) +
    `pt_cash_movements` recorded since (deposits, withdrawals, corrections the broker history does not show; a person
    records them with a reason, audited).
  - difference above `recon_cash_tolerance` (default 0.05) → CASH_MISMATCH. Like every break, it clears only when a
    later run compares the cash and finds it matched.
  - Upstox reports segment margin, not a ledger balance: coverage says NOT_COMPARABLE_MARGIN_ONLY rather than claiming
    a comparison.
- **Fees.** Each COREI fill linked to a broker deal: the broker's commission + fee against `costs.fill_cost` under the
  schedule in force on the deal's day (DEC-154). Outside max(0.05, `recon_fee_tolerance_pct`% of the schedule cost)
  → FEE_MISMATCH. No schedule, or a schedule in another currency than the account's → not compared (coverage
  NO_FEE_SCHEDULE); no FX choice is made silently.
- **Fill confirmation.** A BROKER fill older than `recon_confirm_minutes` (default 10) inside the window the run read,
  with no broker deal carrying its deal ID → FILL_UNCONFIRMED.
- **Money rows are not trades.** MT5 deal types other than buy and sell (balance, credit, charge, correction, bonus,
  commission, interest, dividend, tax) are reported by bridge 0.44.0 with `kind` and no side;
  `pt_broker_deals.kind` stores it. Only TRADE rows can be EXTERNAL_TRADE or broker exits. Earlier bridges dropped
  these rows from the book, which made the balance unexplainable.
- **Performance net of costs (S-7.2).** `portfolio.performance` adds commission, the broker's charges and swap (from
  its deals, in the account's currency, converted to the fill's currency; without a rate the net is withheld with
  the reason), slippage in money (inside realised already: shown, not subtracted again), and net.
  `portfolio.returns` gives the time-weighted return from the equity series: deposits and withdrawals (recorded, or
  broker BALANCE/CREDIT/BONUS rows) are flows, not return.
- **Screens.** Post-trade › Cash ledger (anchor, broker money rows, recorded movements, record a movement, re-anchor);
  coverage now names cash, fees and fill confirmation; Strategies › Performance shows the costs, net and TWR.
- **Settings.** `recon_cash_tolerance`, `recon_fee_tolerance_pct`, `recon_confirm_minutes` in Trading settings.
- **Constraints, not ignored.** The bridge must be updated on the terminal host by the owner; DEMO evidence of a
  reconciled run (Gate C) needs the owner's accounts.

## DEC-157 · Tunnel SSH address separate from the site's name; quiet empty connections (release 1.12.1, 5 Dec 2026)
- The tunnel installer was told to SSH to the site's name. Behind Cloudflare that name resolves to Cloudflare, which
  does not carry SSH, so a tunnel-mode node could never connect. `COREI_TUNNEL_HOST` (server env) names the server's
  own address for the tunnel; without it the site's name is used as before. A setting, not a guess: COREI cannot
  tell from inside which of its addresses accepts SSH from outside.
- Bridge 0.44.1: the terminal pool's readiness probe (open and close a new worker's port) reached the login path with
  no request and logged `KeyError: 'login'`. An empty connection is now closed without a log line.

## DEC-158 · Operator two-factor sign-in, compromised-password check, credential key provider (release 1.13.0, 5 Dec 2026)
- Phase 3b of the solution blueprint (S-8.3, S-8.2).
- **Two-factor sign-in (TOTP, RFC 6238).** Standard library only: SHA-1, 30-second steps, 6 digits, ±1 step for
  clock drift.
  - Set-up: a secret is shown once (text and an `otpauth://` link) and enabled only after a matching code; 10
    recovery codes are shown once and stored as SHA-256 hashes.
  - The secret is encrypted with the credential key, bound to the user id. `scripts/rotate-credential-key.py`
    re-encrypts it with every other secret.
  - A code is accepted once (`mfa_last_step`); a recovery code once. Asking for the code is not a failed sign-in;
    a wrong code is.
  - Enrolled users give the code at sign-in and at step-up (`/operator/reauth`).
  - An administrator can reset a user's set-up (lost phone) with a reason: audited, sessions end.
- **Policy, not a fixed rule.** `mfa_required_privileged` (default OFF) makes ADMIN, TRADING_OPS and RISK_APPROVER
  set it up before anything else. The blueprint asked for "mandatory"; the owner is building and testing, so it is a
  switch to turn on for real trading, and anyone may enrol now.
- **Compromised passwords.** `password_breach_check` (default OFF): new passwords are looked up with the Have I
  Been Pwned range API (only 5 hex characters of the SHA-1 leave the server). If the service cannot be reached the
  password is accepted: a lookup outage must not lock people out of changing passwords.
- **Credential key provider (S-8.2).** `COREI_BROKER_KEY_COMMAND`: a command run without a shell (15 s limit) that
  prints the 32-byte key in base64 (a Vault or cloud-KMS CLI call, or ssh to a key host). Fetched once per process
  and kept in memory; its output is never logged. Without it, the key file works as before. Health names the source.
  No new dependency.
  - Limitation: the rotation script reads the key file. With the command provider, rotate in the key service: export
    the old key to a temporary 0600 file, run the script, store the new key in the service.
- **Found and fixed.** An `if __name__ == '__main__':` block in the middle of `tests/test_users.py` hid two older
  tests from collection. Both now run and pass.

## DEC-159 · Operations: encrypted off-site copies, restore drills, point-in-time recovery, dead-man, escalation, retention (release 1.14.0, 6 Dec 2026)
- Phase 3c of the solution blueprint (S-8.1, S-8.4, S-8.5). The runbook is `docs/BACKUP_RESTORE.md`.
- **Off-site copy.**
  - The nightly job encrypts the newest dump with AES-256-GCM in 4 MiB chunks. Each chunk is authenticated with its
    position and a final flag, so a flipped bit, a reordered chunk or a truncated file is refused.
  - The key is separate from the credential key (`COREI_BACKUP_KEY_FILE`, made by `scripts/backup-crypt.py
    new-key`), so a stolen credential key does not open backups and the reverse.
  - The encrypted file is handed to `COREI_OFFSITE_COMMAND` (no shell; rclone, scp, aws are all fine). COREI does
    not choose a storage provider: no lock-in, no new dependency.
  - Recorded as `md_backups` kind OFFSITE. A failure is a CRITICAL event; "not configured" is a warning.
- **Restore drills.** `scripts/restore-rehearsal.py` also records into `ops_restore_drills`, through psql variables
  so no value is spliced into SQL. Health shows the last good drill with its RPO and RTO, and warns after 35 days.
- **Point-in-time recovery.** `scripts/enable-wal-archiving.sh` (owner, once):
  - sets archive_mode, an archive_command that never overwrites a segment, and archive_timeout of 5 minutes;
  - takes a base backup.
  Health reads `pg_stat_archiver`: archiving off is a warning, a failing archiver is a failure.
- **Dead-man check.** The alert loop pings `COREI_DEADMAN_URL` every 5 minutes and `<url>/fail` when a cycle fails.
  An outside service alarms when the pings stop, which covers the case where COREI itself cannot send an alert.
- **Escalation.** A CRITICAL alert that exhausted its retries is queued once to every active channel (`escalated_at`).
- **Retention.** Policy `ops_retention_days` (default 180, at least 30) covers a fixed list of operational-noise
  tables. Economic and evidence records are never purged.
- **Partitioning (decision).** The one high-volume table, `md_ticks`, is already partitioned by day, archived to
  verified Parquet and dropped after verification (DEC-44). Other tables are either bounded by retention or are
  economic records kept forever. Converting them to monthly partitions would rewrite live tables with foreign keys
  for no measured gain. `scripts/load-test.py` measures ingest and read speed on the real server; partition a further
  table when its numbers or size call for it.
- **Owner (Gate C):**
  - choose the off-site remote, make and store the backup key;
  - set the dead-man URL;
  - run the WAL script and the first restore drill;
  - complete a 10-day DEMO run reconciled.

## DEC-160 · Operations set-up in one command; restore drill on the COREI cluster's own port (release 1.14.1, 6 Dec 2026)
- The owner found the 1.14.0 set-up too manual, and it went wrong in practice:
  - two commands pasted on one line created a stray file;
  - a placeholder dead-man URL was saved;
  - the rclone remote was never created;
  - the backup key was printed into a chat.
- **One command.** `scripts/setup-operations.sh` (sudo, safe to re-run):
  - tidies stray files;
  - keeps or creates the backup folder;
  - creates the backup key, or replaces it with `--new-backup-key` (the old key is renamed, never deleted);
  - asks for and tests the dead-man URL (placeholders refused);
  - sets the off-site command only when the `offsite` rclone remote works for the service user;
  - restarts, runs the nightly job and a restore drill;
  - prints one status table and the steps still left.
  Settings are written through `scripts/ops_env.py`: one line per key, quoted when needed, mode kept.
- **Defect fixed.** The restore rehearsal accepted only port 5432, and every PostgreSQL tool used the default port.
  On this server COREI's cluster listens on 5433 next to another cluster on 5432, so the rehearsal refused to run;
  had it run, it would have used the wrong cluster. Any local port is now accepted, and every tool and the drill
  record use the live database's own port.
- **Defect fixed.** `backup-crypt.py` and `load-test.py` failed under the system `python3`. They now re-run
  themselves once with the platform's virtual environment.

## DEC-161 · WAL archiving and restore drills on COREI's own cluster; the backup key is never printed (release 1.14.2, 6 Dec 2026)
- **Serious defect (1.14.0).** `enable-wal-archiving.sh` used PostgreSQL's default port, 5432. On this server
  COREI's cluster is on 5433, so the script did three things to the other cluster on 5432:
  - turned on its archiving into COREI's WAL folder;
  - restarted every cluster;
  - took the base backup of the wrong cluster.
  COREI itself stayed without point-in-time recovery, and Health showed it ("archive_mode off").
- **The rewrite:**
  - finds COREI's cluster from `COREI_DATABASE_URL` (`pg_lsclusters`) and uses that version's tools;
  - restarts only that cluster;
  - archives one segment immediately so the check is real;
  - takes a base backup only when none exists or archiving was just turned on.
- **Clean-up of the other cluster.** On any other cluster whose `archive_command` points into COREI's WAL folder,
  the script resets `archive_command`, `archive_mode` and `archive_timeout` and restarts that cluster. The WAL and
  base files it produced are moved aside, never deleted.
  - Limitation: if that cluster had its own archiving before 1.14.0, that setting was overwritten then and is reset
    to the default now.
- **`setup-operations.sh`** now runs this step itself.
- **Defect.** The restore drill failed with "Permission denied": the dump is 0600 and owned by the service user, but
  `pg_restore` runs as postgres. The rehearsal, running as root, now opens the dump and passes it to `pg_restore` on
  standard input. Checked on a real cluster at port 5433 with a dump owned by another user.
- **Key handling.** `setup-operations.sh` printed the new backup key, and its output was then shared in a chat. The
  key is no longer printed: the status lists the command to read it on its own, to copy into a password manager.

## DEC-162 · Backtest realism and overfitting control (release 1.15.0, 6 Dec 2026)
- Phase 4a of the solution blueprint (S-4.1, S-4.2).
- **Fill models.** All are optional; the defaults reproduce earlier results exactly.
  - Spread: `NEXT_OPEN` uses fixed ticks; `RECORDED_SPREAD` uses the spread the collector stored on the fill bar, and
    falls back to the fixed ticks on a bar without one (the fallbacks are counted).
  - Latency: decisions reach the market N bars later. The walk is shifted, so nothing is decided early.
  - Slippage: none, fixed bps, or `TCA`, the median slippage of our own broker fills on the instrument over the last
    180 days. TCA is refused, with the reason, when there are none.
  - Participation cap: an entry takes at most X % of the fill bar's volume, rounded down to the lot step; partial and
    volume-limited entries are counted. Exits are filled whole. Volume is in the source's units (MT5 FX volume is a
    tick count, so the cap is meant for exchange data).
  - The optimiser takes the same models.
  - Paper trading already fills at the live bid and ask with its own slippage ticks, so it needs no new model.
- **Registry.** Every backtest stores:
  - the SHA-256 fingerprint of the exact bars it used;
  - the release that produced it;
  - the number of earlier tries on the same account, symbol, timeframe and algorithm. Every combination of every
    optimisation counts as a try.
- **Overfitting measures** (module `trading/overfit.py`, standard library only; methods named, results ours):
  - probabilistic Sharpe ratio, adjusted for skew and kurtosis (Bailey and López de Prado);
  - deflated Sharpe ratio against the best Sharpe expected from N unskilled tries, using the variance of the earlier
    tries' Sharpe ratios;
  - probability of backtest overfitting for an optimisation (CSCV, 8 blocks, 70 splits);
  - 95 % Student-t interval of the mean trade.
- **Comparison.** `/backtests/compare` shows up to 6 runs side by side. The UI explains how to read the measures: a
  range that crosses zero, a deflated Sharpe below 95 %, or a PBO of 50 % or more means "could be luck".
- **Not changed.** Results stay advice: no automatic promotion. The promotion ladder and drift come in 4b.

## DEC-163 · LIVE pilot, drift sequential test and auto-pause, sizing graphs executed (release 1.16.0, 6 Dec 2026)
- Phase 4b of the solution blueprint (S-4.3, S-4.4, S-4.5).
- **LIVE pilot (S-4.3).** A risk approver sets it per deployment with a reason; it is audited and can be ended.
  - Largest order: every quantity the sizing step produces is capped at it.
  - Loss cap: the deployment is paused (demoted) when its realised result falls more than the cap below the result
    when the pilot was set (a stored baseline, so no clock is involved). Quote currency.
  - Demotion on a limit breach or a reconciliation break already exists: kill switches and `recon_kill_on_break`.
  - The ladder BACKTEST → PAPER → DEMO → LIVE stays the existing evidence gate (DEC-149); the pilot is the step
    before full LIVE.
- **Drift (S-4.4).** A one-sided CUSUM runs over each closed trade's result per lot, against the latest backtest's
  per-lot trades (mean and standard deviation): allowance k = 0.5σ, alarm h = 4σ, both settings. Its alarm is one
  more DRIFT reason, beside the existing comparison of averages.
  - `drift_action` ALERT (the default, as before) or PAUSE. With PAUSE the risk engine pauses the deployment, audited
    as actor `risk-engine` with the reasons and alerted as CRITICAL. Only a person resumes it.
  - The drift view now lists paused deployments too.
- **Sizing graphs (S-4.5, C-06).** SIZING bindings are live:
  - target: a deployment id, or a strategy code (all its deployments); the deployment binding wins;
  - the approved graph runs with the instrument, the latest quote and the account. The broker book supplies balance,
    equity and free margin from a fresh snapshot; the paper book supplies its equity for all three (stated);
  - its quantity × the deployment weight is the size, and the graph and version are named in the reason;
  - a graph that cannot run refuses the order (`SIZING_GRAPH_FAILED`) instead of guessing;
  - risk limits and the pilot cap still apply afterwards.
  Risk-check graphs remain recorded only.
- **Moved to 4c:** multi-timeframe deployments (S-4.6, WS-10). They change the deployment key and the runtime, so they
  get their own release.

## DEC-164 · Exposure by risk factor and options risk (release 1.17.0, 6 Dec 2026)
- Phase 4c-1 of the solution blueprint (S-5.2, S-5.3). Phase 4c is delivered as three releases: 1.17.0 (risk),
  1.18.0 (intelligence validation and point-in-time history), 1.19.0 (multi-timeframe deployments).
- **Factors.** Each position belongs to:
  - its ASSET_CLASS;
  - its UNDERLYING (the instrument's underlying, else itself);
  - its CURRENCY: an FX pair is long its base and short its quote currency; anything else carries its quote currency;
  - its SECTOR, when the instrument has one (new optional `cfg_instruments.sector`).
  Every open position of every account in a book is valued at the live mid in the firm currency. Anything that cannot
  be valued is listed, not guessed.
- **Correlation.** EWMA (λ = 0.94, the RiskMetrics convention) of D1 returns of the held instruments, over their shared
  bars. It is shown only with at least 30 shared returns.
- **Factor limits.** `MAX_FACTOR_GROSS` / `MAX_FACTOR_NET` are FIRM scope and name their factor (`risk_limits.factor`).
  They are checked before each order with positions, every working order and this order, the worst case for net, as for
  the existing firm limits.
- **Options risk.** Option positions are grouped by underlying:
  - Black-76 on the underlying's price (r = 0), with implied volatility from each option's own mid;
  - delta in units of the underlying and in option lots, gamma, vega (per vol point) and theta (per day);
  - a 7 × 5 grid of spot −5…+5 % by volatility −10…+10 points, by full revaluation;
  - linear positions in the same underlying add their delta and their P&L in the grid;
  - an option without a price, terms or a solvable volatility is listed and not counted.
  These are model estimates; broker margin and greeks may differ.
- **Greek limits.** `MAX_OPTION_DELTA` / `GAMMA` / `VEGA` on `UNDERLYING:<symbol>`, checked before each order with
  working orders included. If the underlying cannot be priced, or a leg cannot, the order is refused: never
  unchecked.
- **Screens.** Risk › Factors & correlation; Risk › Options risk; Risk › Limits › Factor and option limits.

## DEC-165 · Intelligence validation and stages; bar imports with lineage (release 1.18.0, 6 Dec 2026)
- Phase 4c-2 of the solution blueprint (S-4.8, S-4.7).
- **Labels (point-in-time).**
  - Forward return over h bars.
  - Triple barrier: the first of ±k × ATR(14) touched within h bars, with the ATR known at the event bar. When a bar
    touches both barriers, its close decides.
  Only the label looks ahead; scores never do.
- **Validation.** Purged walk-forward over consecutive folds (default 5):
  - an event whose label window crosses its fold's end is purged;
  - each later fold starts after an embargo of h bars;
  - per fold: the IC (Spearman);
  - overall: mean IC, its t-statistic and IR, hit rate, the Brier score of the score read as p(up) = (score + 100)/200
    against the base rate, the Brier skill score, and a 10-bin reliability curve.
  Every run is stored (`intel_validations`) with its data fingerprint.
- **Stages** (`intel_stages`): SHADOW (recorded only), ADVISORY (shown with its reliability), GATING (may block or size).
  - Promotion only as far as a validation of that subject supports. Demotion is always allowed. Audited.
  - Supported: GATING when events ≥ `validation_gating_min` (1000), Brier skill > 0 and IC t ≥ 2; ADVISORY when events ≥
    `validation_advisory_min` (200), mean IC > 0 and IC t ≥ 1.5; otherwise SHADOW. Both thresholds are policies.
  - LIVE rule: activating a LIVE SIGNAL_BLEND deployment needs each of its signals at GATING. This can be the formula
    itself or a definition of it with the same core parameters. Paper and backtests are unaffected.
- **Validators.**
  - Signal library: any formula or definition, on stored bars.
  - Options intelligence: its own labelled p(up) forecasts, Brier against the base rate and IC per fold. It already
    learns and calibrates (1.1.0); this adds the shared registry and stages.
  - Market engine and execution intelligence: no validator yet, so they can be held at shadow or advisory only. The
    blueprint's gate D allows "kept advisory".
- **Bar imports (S-4.7).**
  - A CSV (time, open, high, low, close[, volume, spread]) lands in `md_bars` with source IMPORT and an `md_imports`
    row: vendor, licence terms, SHA-256 of the file, rows added and kept, first and last bar.
  - Collected and broker bars are never overwritten (gaps only).
  - One malformed row refuses the whole file.
  - Backtests, validation and screens read imported bars like any other.
  - The option-chain history import (1.1.0) already existed.

## DEC-166 · One strategy on several timeframes (release 1.19.0, 6 Dec 2026)
- Phase 4c-3 of the solution blueprint (S-4.6, WS-10). Supersedes DEC-101 §6 (the timeframe was only a property of the
  strategy version).
- **Key.** A deployment may set `timeframe` (M1 … D1). Blank runs the version's own timeframe, and that timeframe sent
  explicitly is stored as blank, so the same run cannot exist twice. The key is strategy × instrument × account ×
  timeframe (migration 085 replaces the unique constraint with an index).
- **Runtime.** Only the timeframe is overridden; every other parameter stays the version's. The shared deployment
  read (`trading.common`) applies it, so the runtime, manual signals, ideas, decisions and execution use it. Strategy
  health, the chart, desk runs and the paper account view show the deployment's timeframe.
- **Separate and shared.** Each timeframe is its own deployment: its own signals, position, pilot cap, drift and
  record. The account × instrument net position and every firm, account and instrument risk limit are shared, as they
  already were across strategies.
- **Changes.** Changing the timeframe of a running deployment is like changing its instrument: pause first, give a
  reason, then activate again.
- **Evidence.** LIVE broker activation checks the evidence of the version on the deployment's timeframe:
  - backtests of these parameters on it (a backtest may now run a version on another timeframe);
  - the paper record of deployments that run it;
  - the 1.18.0 signal gate on those parameters.
  Approval of the version itself is unchanged (its own timeframe).
- **Desks.** A workspace desk keeps running the version's own timeframe and leaves timeframe overrides alone (they
  are separate runs, created in Strategies › Deployments).

## DEC-167 · Credential key reachable; bridge node address and mode; route node switch (release 1.19.1, 6 Dec 2026)
- **Incident.** From 5 Dec, every saved password, bridge token and broker login failed with "Credential key file is
  missing or unreadable".
  - Account routes failed with BRIDGE_NOT_CONFIGURED.
  - The Upstox login answered "Internal Server Error".
  - Setup said "Credential encryption is not set up".
  - Cause: `scripts/enable-bridge-tunnels.sh` ran `install -d -m 0750 /etc/corei-os-mini`. That locked the settings
    folder to root, so the service user could no longer reach its key. The health check reported this as OK.
- **Fix.**
  - The tunnel script no longer touches an existing settings folder.
  - Every deployment repairs the folder: 0755, with the key 0600 and owned by the service user. It prints what it
    repaired.
  - A key failure answers 503 with the reason and the fix (it was a bare 500). Setup shows the real reason, and the
    health check fails.
- **Bridge node address.**
  - A Direct node's host may not be a proxy (Cloudflare) address. This is checked on create, edit and enrolment.
  - `my-laptop` held 162.159.124.14, a Cloudflare address, so COREI could never reach it.
- **Mode switch.**
  - A node switches between Direct and Tunnel on the node itself. It becomes PENDING with a new one-time code; the
    machine runs the installer again.
  - Its account routes are kept, and are skipped while the node is pending. This is audited.
  - Earlier the only way was to delete the node and its routes.
- **Accounts.**
  - Each bridge route shows a node picker that switches the machine in place.
  - "Use bridge …" buttons show a node that does not answer as such (for example "(unreachable)") instead of offering
    it as a working choice.

## DEC-168 · Upstox V3 market-data stream (release 1.20.0, 6 Dec 2026)
- Phase 5a of the solution blueprint (S-1.2, first in the adapter order: "Upstox V3 streams").
- **Stream.**
  - The Upstox reader opens the V3 WebSocket: GET `/v3/feed/market-data-feed/authorize`, then the one-time URL.
  - It subscribes in full mode (up to 1500 instruments per request, sent as binary frames, as Upstox requires).
  - It publishes the same quote lines as before: last trade, best bid/ask, today's volume, and the trade time as the
    source time (only when a new trade happened).
  - Subscribe and unsubscribe commands go to the open stream.
- **No new dependency.**
  - Frames are protobuf (MarketDataFeedV3.proto). COREI decodes the wire format itself, with the field numbers taken
    from Upstox's SDK 2.31.0 schema. Unknown fields are skipped, so a newer proto does not break it.
  - The WebSocket client is standard-library code (RFC 6455: masked client frames, fragments, ping/pong, close).
    Reads are resumable, so a timeout in the middle of a frame loses nothing.
  - This avoids adding the protobuf and websocket packages to the server for one adapter.
- **Safety.**
  - The first streamed prices are compared with one REST snapshot. If any instrument is more than 1% apart, the
    stream is dropped and the reader polls. No price from an unchecked stream is published.
  - If the stream never comes up (no V3 entitlement, an outage), the reader polls at once rather than wait without
    prices.
  - If the stream drops repeatedly (5 times in a row), it polls. The switch is announced, recorded as a source
    event, and shown on the source.
- **Choice.** Each Upstox server has a "Market data feed" setting:
  - AUTO (default) or V3: stream, with polling as the fallback;
  - REST: polling only.
  The collector names the feed in use (Market data › source › Details › Feed).
- **Not in this release** (next Phase 5 steps, kept open):
  - option-chain streaming per strike and option greeks from the stream;
  - depth beyond the best level;
  - the portfolio stream (order, position and holding updates).

## DEC-169 · Upstox portfolio stream: pushed order updates ring the look-up (release 1.21.0, 6 Dec 2026)
- Phase 5b of the solution blueprint (S-1.2: Upstox V3 streams, the order and portfolio half).
- **Stream.**
  - Each Upstox account with today's login keeps one portfolio WebSocket for order, position and holding updates:
    GET `/v2/feed/portfolio-stream-feed/authorize?update_types=order,position,holding`. If Upstox does not offer the
    authorised URL, COREI uses its direct URL with the bearer header.
  - The dispatcher loop starts and stops streams every 30 s, following logins. A missing login stops the stream
    until the next login. Failures back off up to 5 minutes.
- **A doorbell, not a second owner.**
  - An order update finds the COREI order by Upstox order ID or by COREI's tag, on that account only. It then runs
    the dispatcher's own look-up (`execution.check_one`), the same one the 15 s sync runs.
  - Fills are still applied once each by trade ID, and every state change still goes through the order engine.
  - Nothing in a pushed message is written to an order, so a malformed, replayed or forged message cannot move an
    order or book a fill.
  - The 15 s sync stays as the safety net.
- **Reconciliation.**
  - An update for an order COREI did not send (placed at the broker by hand), or a position or holding change, asks
    for a reconciliation of that account. This happens at most once a minute per account, so a burst of updates is
    one read.
  - An update for an order COREI already settled does nothing.
- **Choice and view.**
  - Each Upstox server has "Order updates": ON (default) or OFF (15 s look-ups only).
  - Execution › Broker connections shows each stream: state, connected since, last update, count and problem.
- **Not in this release:** GTT order updates (not used by COREI).

## DEC-170 · Usability: first-run mode, confirmation per mode, tunnel address, one bridge per machine (release 1.22.0, 6 Dec 2026)
- UX backlog UX-01, UX-02, UX-03 and UX-05 (from the owner's 5 Dec feedback). UX-04 (the guided operate path) is
  1.23.0.
- **UX-01, first-run mode.**
  - A platform mode nobody chose (no row, or only the system default) is reported as `chosen=false`. It still runs
    Production rules: strict gates and 15-character passwords.
  - A bar above every screen asks once: Development or Production, one click for an administrator. It is audited with
    the reason "First-run choice".
  - A password confirmation refused because the password is below the current minimum now answers
    PASSWORD_BELOW_MINIMUM. The message gives the mode, the minimum, and both fixes: change the password, or switch
    to Development.
  - The mode texts now give the real Production minimum: 15, not 6.
- **UX-05, confirmation per mode.**
  - Development: a password confirmation lasts `reauth_minutes_development` (default 60; 0 = none asked in
    Development).
  - Production: it lasts `reauth_minutes` (default 5).
  - The dialog says where both are set. Production is unchanged.
- **UX-02, bridge setup.**
  - The tunnel's SSH address is set in Setup › Bridge nodes (administrators), without editing a server file. The
    order of use is: that setting, then COREI_TUNNEL_HOST, then the site name.
  - A Cloudflare address is refused.
  - "Test from this server" resolves the address and opens port 22. It reports a proxy, a name that does not
    resolve, or no SSH answer.
  - A new node at "Windows PC" is guided to Tunnel, with a warning if Direct is kept.
  - Already in 1.19.1: proxy hosts refused; switching between Direct and Tunnel.
- **UX-03, one bridge per machine.**
  - A node that enrols from a machine (same machine name) takes over the other working nodes of that machine. Their
    account routes move to it; where the account already goes through it, the old route is switched off, not
    deleted.
  - The old nodes are switched off and marked "replaced by …". This is audited in the same transaction.
  - The installer's answer lists what was replaced.
  - `keep_other_nodes` keeps them, for several bridges on different ports set up on purpose.
- Migration 086: the policy `reauth_minutes_development` and the column `cfg_bridge_nodes.replaced_by`.

## DEC-171 · The operate path: one list from set-up to a reconciled trade (release 1.23.0, 6 Dec 2026)
- UX-04 (owner, 5 Dec 2026): going from set-up to a running strategy needed too many screens and too much prior
  knowledge.
- **One list per track** (Paper, DEMO, LIVE), in Setup › Operate path:
  1. Choose the platform mode (UX-01).
  2. The track's set-up gates. These are reused from `setup_gates.status`, with their levels and overrides, not
     re-implemented.
  3. Deploy a strategy (an active deployment on the track).
  4. The strategy runs (evaluated by the runtime in the last hour, with its last error).
  5. First order and first fill (in 30 days).
  6. Reconciled: every traded account reconciled in 24 h, with no open break. On Paper, COREI is the book, so this
     step is always done.
- **Real data only.** Every step is computed on each read and is never ticked by hand. A stopped runtime or an open
  break reopens its step.
- **Tracks are separate.** Paper activity never counts for DEMO or LIVE.
- **Next.** The next step is the first not done. Every step names its screen (view and section) and opens it. All
  steps stay visible.
- **Next step always visible.** A top-bar chip "Next: …" for the firm's target track; it can be hidden in Settings ›
  Top bar. Its tooltip gives what is missing and the fix, and a click opens the screen.
- **Advanced controls kept.** Every existing screen is unchanged; the path only points at them. It is read only: it
  never starts, sends or changes anything.

## DEC-172 · End-to-end check through the strategy path (release 1.24.0, 6 Dec 2026)
- The last step before Gate E (owner, 6 Dec 2026). Each stage had its own tests, but nothing on the owner's
  installation proved the whole chain in one run.
- **One run per deployment.** Setup › Operate path › End-to-end check records each step with its time:
  1. Fresh price (at most 2 minutes old), with the market open.
  2. A BUY signal through `signals.manual`, the runtime's own path: validation, decision, risk, order sending.
  3. The fill, then the position.
  4. A FLAT signal and its fill.
  5. Flat again.
  6. Reconciled: on a broker account, `posttrade.reconcile` and then no open break; on paper, COREI is the book.
  It stops at the first failed step and says why.
- **Evidence.** A pass writes evidence (gap E2E-FLOW; kind TEST on paper, DEMO_RUN on DEMO). The operate path's last
  step, E2E_CHECK, is done with a pass in the last 7 days.
- **Safety.**
  - Never on LIVE: a LIVE pilot is the owner's own decision, order by order.
  - DEMO needs the environment typed and the password confirmed, because it sends a real minimum-size order and its
    close.
  - Before anything is sent, it refuses: an inactive deployment, a deployment already holding a position (it never
    trades over one), a closed market, or a stale price.
  - It goes through risk and order sending like any signal, and never cancels or amends: an order left working is
    reported with its ID.
- Migration 087: `tr_e2e_runs`.

## DEC-173 · Fixes from the owner's site test: drawdown after a capital change; collector feed (release 1.24.1, 7 Dec 2026)
- **False drawdown.**
  - What happened on the live site: METAQUOTES_DEMO's paper book had 100,000 starting capital, and its equity was
    recorded at about 100,006. On 28 Nov the capital was set to 1,000.
  - A book's peak was the highest equity ever recorded, so the drawdown read (100,007 − 1,007) / 100,007 = 98.99%.
    The loss limit then engaged 7 deployment kill switches automatically.
  - The book's peak now counts only from the last capital change (`pf_accounts.updated_at`, which only `set_capital`
    moves). The account-wide peak was already reset there. A real fall after the change still counts.
  - The kill switches already engaged stay engaged: releasing them is the owner's decision.
- **Feed not shown.**
  - The collector knew how each source delivers (UPSTOX_V3_STREAM or UPSTOX_REST_POLL, 1.20.0), but the saved status
    row had no column for it. Market data › Details never showed it.
  - Migration 088 adds `md_collector_status.feed`, and the collector writes it.
  - The 1.20.0 screen test used invented data, which is how this was missed. The new test goes through the database.


## DEC-174 · Evidence spine and honest guidance (release 1.25.0, 7 Dec 2026)
Source: the whole-project counselling of 7 Dec 2026 (project doc `claude/ai-counselling-report-2026-12-07.md`). Its
central finding: every stage records its own part well, but nothing bound a running deployment to the research that
justified it, and some guidance could show green without proof. This release binds the chain without removing any
option. Each point names its counselling row (CR-n in `GAP_REGISTER.md`).
- **UTC is the time base of every database session (CR-41).**
  - `persistence._connect` adds `-c TimeZone=UTC` to the URL's own options (a search_path in the URL is kept).
  - Why: with PostgreSQL in Asia/Kolkata, sessions returned +05:30 times and evaluated `::date` / `current_date` in
    IST. In that setting 13 tests failed, including the outage backfill storing no broker bars.
  - CI now sets the test database to Asia/Kolkata, so a session that forgets the pin fails in CI.
  - Display in local time stays a screen concern; the trading-day time zone setting is unchanged.
- **Approval names what its evidence covers (CR-03).**
  - The evidence and the approval snapshot carry `scope`: instrument, symbol, timeframe, how many backtests of these
    exact parameters exist and how many were net positive. An approval can no longer silently stand for "the newest of
    several tries on another instrument".
  - New check DEFLATED_SHARPE, value `min_dsr`: the deflated Sharpe ratio (already computed since 1.15.0) must reach
    it. PROFESSIONAL 0.50, INSTITUTIONAL 0.90, RETAIL and NONE off. It is a profile value, so the owner can override it
    (Strategies › Evidence policy). Versions approved before 1.25.0 stay approved.
- **LIVE evidence is per instrument and timeframe on every path (CR-04).** Activating a deployment already checked the
  instrument and timeframe; a desk plan, a desk's LIVE start and the setup gates now pass them too.
- **A deployment stores its evidence run (CR-06, migration 089).**
  - `evidence_backtest_id` with `evidence_source`:
    - CHOSEN: the proposer chose it ("From this run" in the strategy workflow, or the evidence run carried by
      "Propose Paper deployment");
    - MATCHED: COREI found the newest run of this version on this instrument and timeframe;
    - BACKFILLED: linked by the migration for deployments that existed before.
  - A run of another version is refused.
  - Every read shows the deviations (no run, another instrument, timeframe or parameters). They are advisory on Paper
    and DEMO; LIVE keeps its own gate.
  - Drift compares with this run first, then with a run on the same instrument, and says which baseline it used.
- **The Operate path says what is proven (CR-05).**
  - A gate passed by override shows OVERRIDDEN (amber), and the page counts overrides.
  - New step STRATEGY_ORDER: a filled order that the strategy created itself (source RUNTIME or REALIGN). Tickets, the
    end-to-end check's manual signal, flatten and protection orders do not count.
  - On Paper, RECONCILED compares each paper position with the signed sum of its fills; it no longer passes by definition.
- **Manual signals use governed time (CR-18).** A manual signal (and so the end-to-end check) is stamped with the
  deployment's last closed bar. Its expiry still runs from when it was made. With no recent bar, the clock is used and
  the explanation says so.
- **DEMO minimum at dispatch for PROFESSIONAL (CR-14).** A limit removed after DEMO switch-on now stops the next DEMO
  order. RETAIL keeps the switch-on check; the override `enforce_demo_at_dispatch` still sets either way.
- **Risk graphs are labelled advisory (CR-13).** The pre-trade engine does not run them yet; the built-in limits are the
  only blocking checks. Enforcing them stays a proposal.
- **Compare up to six runs on the screen (CR-40)**, as the server already allowed.
- **The gap register opens with a current-status table (CR-20, CR-43).** Stale rows were corrected (G-P2-04, IG-G3).
  `release_check.py` reports source files without a "Must never" header line, without failing yet (CR-29).
- Not changed (owner decisions, CR-07, CR-11, CR-12, CR-15, CR-23): definition of done, the database console in
  Production, exact price storage, mandatory size at proposal, Indian multi-account scope.

## DEC-175 · Complete the options without narrowing them (release 1.26.0, 7 Dec 2026)
Source: the owner's approval of 7 Dec 2026 of CR-11, CR-12, CR-15, CR-23 and simplifications P-A, P-C, P-D, P-E, P-F,
P-G, with the instruction "do not narrow the options; user friendly, flexible, adaptable, scalable", plus CR-10, 17,
19, 21, 22, 25, 30–32, 34–39 and 42. Rule applied to every item: a new choice is added beside the old behaviour, the
old behaviour stays available (usually as the default), and every choice is audited.
- **Capital as dated events (CR-10, migration 090).** INITIAL, RESET, DEPOSIT, WITHDRAWAL rows, insert-only. Drawdown
  runs from the last INITIAL or RESET and is not moved by deposits or withdrawals; a withdrawal may not take capital to
  zero or below. Before: one overwritten amount.
- **Explicit size (CR-15, migration 091).** `sizing_source` DEFAULT or EXPLICIT; SIZE_DEFAULT is an advisory. The
  evidence profile option `require_explicit_size` (on for INSTITUTIONAL, off for the others, any firm may change it)
  refuses activation on the default size. Not mandatory for everyone: retail keeps a one-click start.
- **Scan by version (CR-17).** Latest approved (default), newest including drafts, or pinned version ids.
- **Why backtests differ (CR-32)** and **pinned blend definitions (CR-31)**: Compare lists each differing input with a
  verdict; a signal blend stores the definition version it was built from.
- **End-to-end scenarios (CR-19, migration 092).** FLOW gains a lineage step and the paper book check; RISK_REFUSAL
  engages a deployment kill switch, proves nothing leaves COREI, then releases it.
- **Sessions (CR-21, migrations 096).** Exchange holidays in paper fills, signals and the clock; optional per-instrument
  trading hours (zone + windows, overnight windows allowed) checked together with the market session. NULL = as before.
- **Backup feed (CR-22, migration 093).** A second mapping for the same instrument read only while the primary is
  stale (default 180 s, 30–86 400); orders still go to the deployment's own account.
- **Indian account scope (CR-23, migration 094).** Firm policy `india_account_scope`: OWN_ONLY, OWN_AND_FAMILY
  (default), CLIENTS_REGISTERED (needs registration type and number; each client account keeps its mandate). Applies
  only to TRADING on an Indian (SEBI) provider; READ_ONLY monitoring of any account is always allowed. The policy records
  the firm's decision; it is not legal advice — the owner confirms it with compliance.
- **Exact prices (CR-12, migration 095).** Chosen: exact NUMERIC views and `md_exact()` over the stored doubles, and the
  order path's existing Decimal-at-tick conversion. Not chosen now: rewriting md_ticks/md_bars/md_latest as NUMERIC
  (rewrites every partition; 19 readers would move to Decimal arithmetic). It stays an available option.
- **Database structure changes (CR-11, P-F).** `apply` AUTO (default: migration file in Production, apply in
  Development), APPLY, MIGRATION. A draft is executed and rolled back, so the file is known to run, then audited
  (DB_MIGRATION_DRAFTED). Both editors are one console (Infrastructure › Tables: spreadsheet and editor modes).
- **One readiness engine (P-A).** `GET /api/trading/readiness` composes setup gates, operate path, pre-LIVE policy and
  deployment readiness into one list with one state vocabulary; it owns no rule, so it cannot disagree with them.
- **One home per record (P-C)**, **glossary (P-D, CR-27, CR-42)**, **role layouts and layout sync (P-E, CR-38)**:
  every duplicate view stays and names its home; 25 terms with former names kept in search; a role layout only pins;
  the layout may follow the account (default: this browser, as before).
- **Documentation map (P-G).** `docs/README.md` says which document is authority, direction or history.
- **Formula catalogue (CR-25), ticket drafts (CR-36), loading state (CR-39), options vocabulary and fees (CR-37).**
- **Optional intelligence service (CR-34).** `corei-os-mini-intel`, off unless COREI_INTEL_SERVICE=on; one lease
  (`intelligence-engine`) guarantees a single engine; the API loop stays as hot standby.
- **Gateway (CR-35).** SSE quote stream and backtests (≤ 400 days per run, own runs only, account scope enforced).
- Not done in this release: converting stored price columns (CR-12 option), partial/UNKNOWN/restart E2E scenarios
  (CR-19), broker-read session hours (G-MD-04), further file splits (CR-30), timeframe copy vs override (CR-16).

## DEC-176 · Owner decisions of 7 Dec 2026 and the verification build (release 1.27.0)
Source: the owner's answers of 7 Dec 2026 (12:36 IST) to the eight owner items of the counselling report, and the
instruction to build the six "no decision needed" items. Every choice below keeps the other options available.
- **CR-01 — soft freeze (option C).** Until the first DEMO trade is reconciled, releases carry fixes, verification and
  the agreed build list only; new features wait. The owner is still clearing an order error ("probably an internal
  limit setting"), to be looked at with him.
- **CR-07 — definition of done and starting choices, as recommended; nothing narrowed.**
  - Done means, per level (Paper → DEMO → LIVE pilot): one strategy-originated order traced end to end (FLOW with
    LINEAGE); one risk-refused order with zero dispatch (RISK_REFUSAL); an uncertain outcome resolved without a
    duplicate and a restart survived (Paper drills now, the DEMO run next); reconciliation clean against a real broker
    account; an off-site restore rehearsed; at least two brokers and two accounts covered.
  - Starting choices (defaults, all adjustable): XAUUSD on the VT Markets MT5 DEMO through the terminal bridge; one
    simple tested rule (EMA crossover, M15) approved by a second person; pre-live = Paper drills, then 10 DEMO trading
    days with clean daily reconciliation; risk = Professional profile, minimum lot (0.01), at most one open position,
    daily loss about 1% of equity, kill switch tested once.
- **CR-08, CR-09, CR-24, CR-33 — owner actions** (DEMO route proof; off-site backup later; Upstox algo-ID and rate
  limit by e-mail; load test later).
- **CR-12 — option A**: exact NUMERIC views now; converting the stored columns stays available for later.
- **CR-23 — keep every option** (own, own + family, registered clients); registration may come later.
Built in 1.27.0:
- **CR-19 Paper drills** (migration 097): PARTIAL_FILL, UNKNOWN_OUTCOME, RESTART through the order engine's own
  functions, refused on broker tracks (forcing faults on a real account is unsafe; DEMO uses FLOW and reconciliation).
- **CR-16** timeframe override vs copy to timeframe: advisory TIMEFRAME_OVERRIDE; evidence-profile option
  `require_timeframe_evidence` (on for INSTITUTIONAL only, so no existing desk is blocked); one shared activation rule
  for Strategies › Deployments and desk starts (it also brings CR-15's explicit-size rule to desk starts).
- **CR-30** splits: workspace_plan.py and venue_setup.py (lazy re-exports keep every import and patch working).
- **CR-29** header rule enforced by release_check.
- **CR-35 / IG-G1** COREI asks CORE-AI (migration 098): signed, scrubbed of secret-named keys, recorded, advice only.
- **G-MD-04** broker session hours (migration 099): COREI_Push EA 1.02 sends SymbolInfoSessionTrade with the server
  offset; the operator applies them to an instrument. The offset is the one at the push; re-read after a DST change.
- **CR-20** older register rows re-verified against the code.

## DEC-177 · Risk intelligence, end to end (release 1.28.0)
Source: the owner's instruction of 7 Dec 2026 (22:18 IST) to build the full risk intelligence design ("COREI Risk
Intelligence — end-to-end design", Claude Doc) at once, plus two fixes (workspace tab close, option chain expiry).
Owner decisions still open were taken at the recommended defaults, each a setting the owner can change:
- Retail responds automatically, warning first; Institutional is approval-led with an automatic HALT at 100% of a
  loss limit; flatten waits for a person in every mode by default (playbook LOSS_BREACH, editable).
- When the risk system is degraded (monitor behind `degraded_after_seconds`) new risk is refused: REDUCING
  (`degraded_state`; HALTED also allowed; "active" is not offered). A fresh install that has never run the monitor is
  not blocked; Monitor health shows NEVER_RUN.
- Behaviour guard on in Retail (`behaviour.on` turns it on elsewhere).
- Firm currency: unchanged, the owner's choice (firm-wide limits still need it).
- India F&O SPAN margin: kept as an option, not modelled in this release.
Design choices:
- States are graded (CAUTION < REDUCING < HALTED < FLATTEN), tightest covering wins, a looser state is refused while a
  tighter one is set (release first); kill switches stay and read as HALTED. Leaving a manually set state on a LIVE
  scope needs a second Risk approver with four-eyes on.
- Playbook steps are idempotent per (trigger key, step); cancels and flattens run after the monitor's transaction
  commits, through trading.oms; UNKNOWN orders are never cancelled or resent.
- What-if calls the real gate inside a savepoint that is always rolled back, so its verdict equals the gate's.
- Soft limits warn only; adaptive limits only tighten (floor × value); MIN_ limits (cool-down) are tighter when higher.
- Budgets are applied by writing limits (budget_id), so the single gate enforces them.
- Monitor time is database time (operational); trading checks keep governed event time.
- Scenario additions are labelled illustrative, not historical data.
Not done: Monte Carlo VaR, order-book depth, live utilisation of desk/strategy limits, SPAN.

## DEC-178 · Risk intelligence part 2: SPAN, Monte Carlo, depth, scope utilisation, correlation sizing, enforced risk graphs (1.29.0)
Source: the owner's instruction of 8 Dec 2026 (01:14 IST) to build the items left open by 1.28.0.
- **SPAN-style margin** is COREI's own estimate.
  - Seeded parameters are labelled ILLUSTRATIVE, and every result names its parameter source and version.
  - It replaces notional ÷ leverage in the gate only when `india_span.gate` is on (off by default: the owner turns it
    on after loading the exchange's values). MAX_SPAN_MARGIN_PCT works either way.
  - The broker's margin stays the binding figure.
  - Not modelled: calendar-spread charge, inter-commodity credit, net option value credit, delivery margin.
- **Monte Carlo** draws come from a seeded generator and are converted to Decimal before any money is computed. The
  statistics are Decimal.
- **Depth:**
  - The latest book per symbol only (no history).
  - Stale or missing depth refuses under a hard depth limit (fail closed).
  - Units = quantity × contract size, compared with the source's volume units.
- **Scope utilisation** shows, per scope, the account closest to the limit, measured the way the gate measures it.
- **Correlation sizing** only shrinks (it is never above 1). It is off by default (owner setting).
- **Risk graphs:**
  - ENFORCE is the default for new bindings. Existing bindings are ADVISORY until a Risk approver re-binds them.
  - A failing graph refuses by default.
  - Graphs run only for new risk (never for reducing orders) and can only add a refusal.
- **Projection of time to breach:** capped at one week (beyond that: none).

## DEC-179 · Strategy intelligence: one case per strategy, gates G0–G6, research depth, live health (1.30.0)
Source: the owner's instruction of 8 Dec 2026 (03:37 IST) to build the strategy intelligence design end to end, with
the proposed defaults for the open decisions.
- **Wrap, not rewrite.** The case sits over the existing records (strategies, versions, deployments, backtests,
  optimisations). The old readiness judges and screens stay; the gate engine is the one that moves a case.
- **Mode defaults** (owner may change in Strategy intelligence settings):
  - thresholds: min trades 30 / 100 / 200, data days 180 / 365 / 730, robustness 50 / 60 / 70, PBO ≤ 0.5 / 0.4 / 0.3,
    DSR – / 0.5 / 0.95, walk-forward efficiency – / 40 / 50 %, paper days 10 / 20 / 20, pilot days 0 / 5 / 10
    (retail / professional / institutional);
  - live regime check WARN / REFUSE / REFUSE; on decay PAUSE / NOTIFY / CASE; AI assistant on / on / off;
  - waivers only in professional and institutional, at most 30 days; G6 never waivable;
  - real-money activation gated by the case only in institutional mode by default.
- **Determinism:** robustness uses a seeded generator and in-memory replays (not counted as extra trials); money and
  P&L stay Decimal.
- **Safety:** nothing in `stratintel/` places orders. The monitor only pauses (retail decay action, through the
  existing audited pause) and never resumes. A regime-check error never blocks trading by itself (logged).
- **Limits:** options structures are previewed, not executed; the challenger is a shadow replay; context is shown and
  used by the regime check, not yet a rule input.

## DEC-180 · Strategy Studio is where one strategy lives: one definition, one flow (1.31.0)
Source: the owner's instruction of 8 Dec 2026 (07:20 IST) to build the Studio design end to end with all options kept.
- **One definition** per strategy version (schema 2) composes the version's algorithm and parameters; the logic
  fingerprint is the 1.30.0 one (algorithm, parameters, universe), so gates, compliance and the Studio agree.
- **Owner decisions, as proposed:** (1) RULES is the default form written by the Guided and Rules views; rules convert
  to a calculation graph on request (a STRATEGY_RULE draft to approve), and graphs, signal blends, built-ins and
  ensembles all remain; (2) one strategy lives in Strategy Studio, the Strategies page is the book; (3) desks are shown
  as groups of runs; (4) options structures run on paper only; (5) Simple view for retail, Pro for professional and
  institutional; (6) re-validation every 30 days, run automatically; (7) overrides last at most 720 hours (24 h default).
- **Deviation from the design, recorded:** the design proposed graphs as the canonical stored form. RULES stays the
  default because a graph strategy needs an approved calculation-graph version before it can run, which would add an
  approval to every edit of a draft; the conversion keeps the graph path open.
- **Safety:** an empty decision pipeline keeps every stage ON (unchanged behaviour); logic and risk can never be OFF;
  overrides cannot raise real-money size; a paused run never resumes by itself; structure legs are never re-sent after
  an UNKNOWN; nothing in `studio/` sends an order.

## DEC-181 · Studio completion: one run service, shadow runs, live options legs, rolls, and one navigation (1.32.0)
Source: the owner's instruction of 8 Dec 2026 (10:15 IST) to finish the seven partial items of 1.31.0 professionally and
to clean up the navigation (the duplicate screens removed, their capability kept in the Studio).
- **One run service** (`studio/runs.py`): every run — from Strategies, the Studio, a desk, a challenger or a roll — is
  created by `insert_run` with its origin and audited the same way. A desk keeps its start/stop record (`ws_runs`)
  beside the run it created.
- **SHADOW runs:** a run role beside RUN. A shadow is paper, always signals-only (it can never be switched to ordering,
  and even a manual signal is only recorded), and may run another version of the same strategy on the same instrument,
  account and timeframe; the one-run rule now applies to RUN rows (partial unique index). The strategy book excludes
  shadows. Champion / challenger starts a shadow run of the challenger and compares the live signals as well as the
  replay; a challenger the live shadow does not favour is not proposed.
- **Go-live applies the definition:** the execution layer becomes the run's handoff policy; the risk layer becomes
  STRATEGY risk limits through the risk module (a loosening waits for a second person; unknown kinds are skipped and
  reported). Runs created outside the Studio keep their own settings.
- **Timeframes:** a run timeframe at or above a confirmation timeframe is refused at create and update; an existing run
  in that state holds entries (with the reason on the decision) and lets exits through, rather than stopping.
- **Context features:** event window and option-chain readings are point-in-time rule inputs (a snapshot counts only
  when taken at or before the bar's close and within `context.oc_max_age_minutes`); missing data leaves the feature
  absent, never invented.
- **Options structures through the order engine:** legs resolved to the instrument master's option contracts, hedges
  first, one idempotent ticket per leg, the next leg only after the previous one filled; UNKNOWN, rejected or working
  legs halt the structure and are never re-sent (a Risk approver resolves). Real money only when
  `studio.options_live` is on and a Risk approver opens it. Triggers arm a structure on a run's target and close it when
  the target turns away (strategy monitor, `structures.auto_entry`).
- **AI drafting:** when an AI analyst is configured, the sentence is drafted by it and validated as a RULES definition;
  otherwise or on any failure the deterministic reader drafts it and says why. Nothing is saved until the person saves.
- **F&O rolls:** a flat PAPER run whose contract rule points at a new contract is rolled by the monitor (new run with the
  same settings, activated; the old one ended; linked by `rolled_from`) when `rolls.auto_paper` is on. A run holding a
  position, without a mapping for the new contract, or on real money gets a roll proposal (once a day); rolling never
  trades.
- **Navigation:** Strategies is the book (Book / Research tools / Run & allocate / Settings); the workflow, case,
  robustness, regime, capacity, research log, options, health, why and challenger screens were removed from it and live
  in Studio stages, and their addresses redirect there. The Studio has one stepper (with ✓ where a stage has evidence)
  and the same sub-tabs in every stage; the older workflow builder and scanner are under "All tools".
- **Not verified:** live structures against a real broker (the order engine's answers are simulated in the new tests);
  a WORKING leg is not polled for its later fill (a person resolves it); the live server.

## DEC-182 · Organisations, memberships, role grants and the developer login (1.33.0)
Source: the owner's instructions of 9 Dec 2026 — a developer login with every access and control; individual logins
that see only their own accounts (any broker, forex, crypto, any country, many accounts and instruments); firm logins
where one person may hold one or many duties as the firm's admin authorises; every option kept open; flexible and
scalable. Design: "COREI multi-user, firm and developer access — architecture" (claude.ai doc).
- **Organisations (tenants):** INDIVIDUAL or FIRM. Data existing before this release belongs to HOME. Screens call them
  organisations ("workspace" is already the name of desks in My workspaces).
- **Isolation:** every organisation table carries `tenant_id`, filled by a trigger from the parent record (account,
  connection, run, strategy, version, order, desk) or the request's organisation; FORCE row-level security compares it
  with the request's organisation (set per connection by the API middleware). No organisation context = system context
  (background jobs), which sees all, as before. Shared platform data: instruments, providers, market data, reference
  data, market intelligence, option chains, environment switches, firm policies.
- **People:** a person has memberships; each membership holds role grants (role + scope TENANT/GROUP/ACCOUNT + approver
  + start/end). The classic four roles keep working everywhere: they are derived from the grants in the current
  organisation (umbrella permissions org.admin, trading.operate, risk.approve, org.view). HOME users keep their classic
  roles, mirrored as LEGACY grants (the classic user screen keeps them in step).
- **Developer login:** platform roles above all organisations. The platform owner has every access and control and
  may enter any organisation; each entry needs a reason and is logged; the organisation is notified or asked for
  consent according to OPEN / NOTIFY / CONSENT (platform default per kind, organisation override). Emergency entry is
  always possible and notifies. The home organisation's administrators act as platform while
  `home_admins_are_platform` is on (keeps today's single-firm install unchanged). Broker secrets stay write-only for
  everyone.
- **Platform-wide screens** (infrastructure, database, feeds, bridges, firm policies, the shared catalogue, the classic
  user screen) belong to HOME and platform roles; other organisations use Access.
- **Options kept open (settings, not code):** onboarding modes (owner/family, in-house, invited firms, public
  individuals, public firms) with per-jurisdiction overrides; self-approval SECOND_PERSON / COOLING_OFF / PAPER_ONLY /
  DAILY_REVIEW within platform ceilings; grant approval SECOND_PERSON or DIRECT; duty sets FULL / LEAN / SINGLE_OWNER /
  INDIVIDUAL / CUSTOM; separation-of-duty rules BLOCK / WARN / COMPENSATE; review period; jurisdictions as editable
  rule profiles; catalogue writes PLATFORM_ONLY or ORG_ADMINS; isolation tier recorded per organisation.
- **Not done (recorded as AC-10..13):** every existing endpoint still checks the classic roles rather than a fine
  permission; codes are unique platform-wide; schema/database-per-organisation moves are not automated; crypto and
  multi-asset broker adapters are not built. Not legal advice: public onboarding where serving others needs a licence
  is the owner's decision per jurisdiction.

## DEC-183 · Fine permissions, per-organisation codes, isolation tiers and new venues (1.34.0)
Source: the owner's instructions of 9 Dec 2026 — fix the four open access items now, while the platform is young, and
build all four (permissions, codes, tier moves, connectors); also fix the failed 1.33.0 deploy.
- **The 1.33.0 deploy failure:** migration 105 filled `tenant_id` with an UPDATE, which the insert-only triggers on audit
  and event tables refuse; all migrations run in one transaction, so nothing changed on the server. 105 now adds the
  column with the home organisation as its default (no row is updated) and drops the default. The deploy script prints
  the database's own ERROR / DETAIL / HINT / CONTEXT lines on failure.
- **Fine permissions:** each endpoint answers to one permission (ordered rules in `access/routes.py`, a test fails if one
  has none). A person's permissions come from two places: duty roles (checked against the endpoint's permission) and
  the four classic roles (checked by the endpoint's original role guard, so they keep exactly what they had). Handlers
  that decided by role inline now ask `Principal.may(permission, *classic roles)`. New codes: `trading.view`,
  `risk.case.manage`. Previews and calculations that change nothing need only the matching view permission.
- **Codes per organisation:** unique constraints become (organisation, code); "firm-wide" means the order's
  organisation for limits, kill switches, trading states, playbooks and firm exposure; look-ups by code add
  `tenant_id = corei_ctx_tenant()` (the request's organisation, else home) so they are exact even without row-level
  security.
- **Isolation tiers:** an organisation moves from the shared tables to its own schema, or to a dedicated database run by
  its own COREI instance. Preflight refuses while an order is APPROVED, SUBMITTED, UNKNOWN, CANCEL_PENDING or
  REPLACE_PENDING; a firm-wide HALTED state pauses the organisation; copy, verify (rows + checksum per table) and switch
  commit together. The organisation's requests then run with `search_path = its schema, shared`; its original shared
  rows stay (insert-only rows are never deleted) but are hidden from everyone else (`corei.moved`). Rollback copies new
  and changed rows back (insert-only rows are kept) and renames the schema as evidence. The dedicated-database address
  lives in a server environment variable named on the move, never in the database.
- **Venues:** Binance (spot, USDⓈ-M), Bybit v5, Interactive Brokers (Client Portal Web API through the person's own
  gateway session: COREI never holds the IBKR password; confirmation questions are answered only for message IDs the
  account lists) and FIX 4.2/4.4 order routing (a session per action). Ambiguous answers (5xx, 429, timeouts, unknown
  bodies, dropped FIX sessions after the send) are Lost: the order is UNKNOWN, looked up by its client ID, never resent.
  FIX cumulative quantity and average price become fills of the difference, each once.
- **Alternatives considered:** permission checks inside every handler (rejected: 724 edits, easy to miss one; the
  route map is complete by test); deleting a moved organisation's shared rows (rejected: insert-only audit); CCXT for
  crypto (rejected: an extra dependency, and order-safety classification must be ours).
- **Not verified / open:** the new venues against their real sandboxes; DATABASE-tier instance operations; per-
  organisation firm currency and risk settings (AC-14); persistent FIX sessions (AC-15); tier-aware jobs beyond orders and
  risk (AC-16).

## DEC-184 · Access & Organisations, task first (1.35.0)
Source: the owner's review of 9 Dec 2026 (Access felt incomplete, unclear, not like top companies; "keep this simple,
user friendly and professional") and the approved spec "Access & Organisations — how top companies do it, for a
trading platform"; the four spec decisions took their recommended defaults (one Access menu with sections; owner by
invitation by default or temporary password; family access View by default, Trade switchable; person limits = order
value, daily loss, markets, live yes/no).
- **Pattern:** the admin consoles of Google Workspace, Microsoft Entra, Okta and Stripe, and the user / trader set-up of
  Interactive Brokers, Saxo and broker back offices: a list with counts and search, one page per person or
  organisation with tabs, wizards for creation, a dialog stating the effect for every change, plain-language roles,
  one approvals inbox. Rare and expert options stay under Advanced; nothing is removed.
- **Person limits are risk limits,** not a second limit engine: order value and daily loss write USER-scope limits
  checked by `risk.check` (one authority); live and markets are an entitlement check in `oms.place` before risk, so an
  order outside them never reaches risk or a broker. A flatten (risk-reducing close) always passes.
- **New organisation** creates the organisation, its settings from team size (1 → single owner, direct; 2–5 → lean,
  direct; 6+ → full duties, second person), the owner (temporary password with forced change, or a 14-day invitation)
  and the owner grant, in one audited transaction. Live trading is off unless ticked.
- **Password reset by an organisation** is allowed only for people whose home organisation it is and who hold no
  platform role (a firm cannot take over a developer's or another firm's login).
- **Alternatives considered:** separate "Users", "Groups", "Policies" menus as in cloud consoles (rejected: too many
  places for a trading firm; one Access menu with sections); a separate person-limit engine (rejected: two
  authorities); delegate acceptance before access (deferred, AC-20).
- **Not verified / open:** the screens on the live server; CSV import (AC-18); platform lock / two-factor reset (AC-19);
  delegate acceptance (AC-20); per-organisation firm currency (AC-14).

## DEC-185 · Access navigation, identity and the home owner (1.35.1)
Source: the owner's check of the live 1.35.0 site, 9 Dec 2026 — the Access explorer showed unrelated links, it was
unclear whether the login is the developer, a firm or an individual, and the developer held only classic roles.
- **Explorer and search:** Access publishes its sections like other stage screens; the side bar lists them; the Go to
  list gains every Access destination, with developer-only ones filtered by the person's platform roles.
- **Identity first:** My account opens with who is signed in and in which organisation; sign-in security is shown
  and managed there (the existing two-factor flow), not behind the account menu.
- **Home owner:** the platform owner receives an Owner grant in the home organisation by migration (approved and
  audited by the migration, idempotent). Classic roles stay: removing roles is never done silently.
- **Alternatives considered:** dropping the classic roles (rejected: never remove access silently; folded instead);
  a separate "Profile" screen (rejected: one Access menu).

## DEC-186 · Password minimum 6; one floating-window standard (1.35.2)
Source: the owner, 9 Dec 2026: "keep the password length min 6" (repeated; DEC-110 had set 6, later raised to 15 by
an agent without the owner's decision), and floating windows in different colours, small type, tiny close buttons and
hidden main buttons.
- **Passwords:** one rule, at least 6 characters in both modes; no complexity rules (DEC-109); the breached-password
  check stays optional (DEC-158). `COREI_PASSWORD_MIN_LENGTH` still changes it. Agents must not raise it again without
  the owner. Trade-off stated to the owner: two-factor sign-in, not length, is the protection for the developer login.
- **Windows:** one stylesheet decides every floating surface, loaded last so screen styles cannot drift: theme surface
  and chrome title bar (the colour most windows already used), +1 px type, 40 px title bar, 32 px controls, fit to the
  screen, sticky action row. Menus, the command palette and help pop-ups keep their raised menu colour (they are
  menus, not windows).

## DEC-187 · Density and explain-once, written and enforced (1.36.0, MW-82)
Source: the owner, 9–10 Dec 2026: the core design concept from the start — "no blank space, each pixel should carry
information, readable font size, reduced spacing, neat clean look" — and explanations needed the first time only.
Audit: Claude Doc "Density and explanations audit — COREI workstation" (805 always-on notes, 156 field hints, 25 type
sizes with 125 rules under 11 px, 141 paddings/gaps of 12 px+). Owner's decisions: smallest text 11 px; no "Got it" on
every (i) (only main explanations show once, nothing to click); first visit as default; explanations must never move
buttons or cover windows when they appear or go; field hints into placeholders and (i).
- **Rules D and E** in AGENTS.md (section 4) with numbers; `scripts/check_density.py` fails CI on type below 11 px,
  padding/gap of 12 px+ outside structural offsets, inline chart fonts below 11, and field hints drawn as captions.
- **Mechanisms, not screen-by-screen text edits:** tokens (density.css), the shared stat strip (Kpis), one-line empty
  states, `Info intro` (opens once as a popover), automatic folding of long notes (MutationObserver in Info.tsx), Field
  placeholder + (i). Popovers draw over the page (portal), so reading an explanation never moves the layout.
- **Never folded:** errors, warnings, blocking reasons, LIVE/money, stale data, units, confirmation effects.
- **Not yet:** a per-screen pass on wording (each note keeps its text, now behind (i)); visual sign-off on the live
  server after deploy.

## DEC-188 · Backups under row-level security; 12 px content; a quiet (i) (1.36.2, MW-84)
Source: the owner's check of the live site, 10 Dec 2026 ("something seriously went wrong"; "for many important things
the font size is small, gap is more"; "(i) should not look highlighted, should not grab attention, minimal font size").
- **Backups:** organisation tables carry FORCE row-level security (1.33.0, DEC-182), so pg_dump as the application role
  refused them and every nightly backup since failed. The dump reads through the policy with `corei.tenant_all=on`
  (the policy's own "all organisations" switch) and `--enable-row-security`; it is complete. Alternatives: a separate
  role with BYPASSRLS (needs a superuser step on every server) or dropping FORCE (weakens isolation) — rejected.
- **Type:** content (tables, lists, labels, paragraphs) is 12 px; 11 px only for column headers, badges, captions and
  meta. Measured per screen on the live server before the change.
- **(i):** muted, no border, 11 px; long notes fold into their section title's (i) (one per title), so no row holds only
  an (i); short notes have no (i).

## DEC-189 · Strategy lifecycle: archive by default, delete only what never mattered (1.37.0, MW-85)
Source: the owner, 10 Dec 2026: strategies built for a test or by mistake must be deletable or archivable; the code must
be editable; the Build screen must be clean and show whether a strategy is universal or for one instrument.
- **Archive is the normal way out.** It keeps everything, hides the strategy from working lists and freezes it; Restore
  returns it to its earlier status. A strategy with an open run cannot be archived.
- **Delete is for mistakes only:** admin, re-authentication, typed code, reason; refused once the strategy was approved,
  deployed, produced signals or structure runs. A tombstone records what was deleted, by whom and why.
- **Trials are never deleted.** Backtest and optimisation rows stay, so the deflated-Sharpe trial count cannot be
  lowered by deleting failed attempts.
- **Case events stay append-only** except one narrow exception: the purge of the strategy being deleted, inside that
  transaction (`corei.purge_strategy`).
- **Code changes need a reason** and are audited; links use the id, so nothing breaks.
- **Build screen:** structured fields first, JSON only under Advanced (Pro view); scope shown as a badge everywhere.

## DEC-190 · Access & Organisations completed: one place per action, guard rails in the server (1.38.0, MW-86)
Source: the owner, 10 Dec 2026: "implement all above mentioned … fix each and every point" — the 118-item gap list.
- **One place per action.** People are managed in Access › Team; logins in Platform › Logins; Setup › People points
  there (its older screen stays for the classic roles and observer accounts only it handles).
- **Delete means hidden and signed out, never erased.** A deleted login or organisation can no longer sign in or be
  entered; memberships end; name and e-mail are cleared; trading records and audit stay for retention.
- **Nobody locks out an organisation.** The server refuses removing, suspending, locking or deleting yourself, and the
  last owner; the address rule never applies to a platform login, and the screen shows your address before saving.
- **Two-factor at sign-in is an organisation choice** (off / administrators and approvers / everyone, plus one person);
  the older "sensitive actions" switch keeps its meaning. Default off for existing organisations, so an upgrade never
  locks anyone out on a server without the credential key.
- **Plan limits are enforced by the database** (a trigger named to run after the organisation is filled in), so no
  screen or API path can exceed them.
- **A QR code without a package:** a small encoder in the UI (byte mode, level M, versions 1–15), checked by decoding.
- **Invitations are links;** e-mail is best effort (never fails the action) and the link is always shown once to copy.
- **Not built, and said so:** Google/Microsoft single sign-on and passkeys (they need the owner's OAuth registration and
  a WebAuthn verifier); payments.

## DEC-191 · Measured truth before signals reach execution (1.39.0, MW-87)
Source: the owner, 11 Dec 2026: the platform must have intelligence no other software has; every formula must give a
probability with its strength, the best combination goes to execution with entry, TP1, TP2 and SL on the chart; and one
operations view for all accounts by person, broker, strategy, risk and execution.
- **Probability means measured, not asserted.** A formula's probability is how often its past signals, replayed as the
  real trade (next open, stop, TP1, TP2, costs), reached TP1 before the stop on this instrument and timeframe — shrunk
  toward the wider evidence, shown with its count and borrowed share, conditioned on today's context, validated out of
  sample (purged walk-forward) and compared with a random-direction baseline.
- **Promotion bars are written and automatic; Production is a person's decision.** Validated needs enough independent
  cases, edge over random after costs, t ≥ 3, false-discovery q across the whole run, calibration and stability.
  Only Validated and Production formulas vote; candidates appear only in a research view that is never executed.
- **Combination by independent evidence**, not votes: learned groups, state specialists, meta-labelling, abstain on
  conflict, capped weights, and the selection rule itself tested for overfitting.
- **Control stays with people.** SHOW / ASK / AUTO per watch; AUTO needs Production views (and live evidence on broker
  accounts), waits while the runtime is paused, and drops to ASK by itself on live drift. Orders go only through the
  order engine (risk checks, kill switches, four-eyes for LIVE).
- **One operations model, five lenses**, scoped to what the person may see; saved views are personal unless shared.
- The break-even move of the second leg is an alert until the order engine can amend a filled order's protective stop.
## DEC-192 · The platform is the platform's: installation-wide actions, per-organisation data, screens by audience (1.40.0, MW-88)
Source: the owner, 11 Dec 2026, on the audit of an individual's login: "now fix this, build - merge - push".
- **Every action is platform, organisation or self.** Installation-wide actions need a developer/platform role (or the
  home organisation): one list in `access/gate.py`, checked for every request before the endpoint's own permission,
  and a test that calls every listed route as a customer owner. The classic-role mirroring for owners stays (their own
  trading endpoints rely on it); the gate is what separates the installation from the organisation.
- **Shared tables become per-organisation where a customer writes them** (watchlists, rules and fires, option-chain
  plans, governance evidence). Reference data, holidays, events, FX rates and policies stay shared and are written by
  the platform team only.
- **Two switches for orders:** the platform's master switch per environment, and each organisation's own pause; an
  order needs both. Closing positions is never blocked by the organisation's pause.
- **Logins can be renamed** by the developer or the owning organisation's owner, never by the person themselves (a
  login is what others recognise in approvals and audit). History stays linked by id; the old name is recorded.
- **Screens by audience, nothing deleted:** platform / firm / advanced / everyone, in one map; "Show advanced screens"
  per organisation. The UI hides; the server decides.

## DEC-193 · Hashed app files are cached; the page and the API are not (1.40.1, MW-89)
Source: the owner, 11 Dec 2026: "webpage loading taking too long time", then "fix it in git - merge - push".
- **Measured before changing:** the server, Caddy and Cloudflare answer in under 0.2 s; the owner's browser received files
  at about 5–25 KB/s, and `no-store` on every file made each load download the full app again.
- **Rule:** files under `/assets/` (names carry a content hash) are `public, max-age=31536000, immutable`; `index.html`
  and every `/api` answer stay `no-store`. A release changes the file names, so nothing stale can be served.
- **Compression only for static files** (`encode` inside the static handle): API streams and WebSockets are untouched.
- **Rejected for now:** splitting the app per workspace (largest first-load gain) until the UI tests can load chunks;
  a service worker (offline caching adds a second source of truth for the app version).

## DEC-194 · A GET already on its way is joined, not repeated (1.40.2, MW-90)
Source: the owner, 12 Dec 2026: "all other pages loading taking time", "fix in git - merge - push".
- **Measured:** edge 46 ms, edge→server ≈1.4 s per request; pollers faster than the answers made 141 requests with a
  median of 24 s in 90 s.
- **Rule:** `api()` keeps one pending request per GET path; later callers wait for it and get a copy of the answer.
  POST/PUT/DELETE, bodies and re-authentication retries always go out on their own.
- **Kept:** every screen keeps its own refresh rate; nothing is cached after the answer arrives (the next poll asks again).

## DEC-195 · A workspace loads when it is first shown (1.40.3, MW-91)
Source: the owner, 12 Dec 2026, after 1.40.2: other pages still slow.
- **Measured:** about 100 requests per page load, most for tabs that were not on screen.
- **Rule:** the shared hooks (`useData`, `usePoll`) do nothing while their workspace is hidden and has never been shown;
  after that a hidden tab keeps its last data and stops polling (unchanged). Nothing is removed: every tab still loads in
  full the moment it is opened.- **Research history (same release):** the research run reads every stored bar by default (`history_bars` 0); the
  cockpit and the live check keep the usual window, so screens stay fast. A formula can only be proven on enough events;
  six months of H1 gave 66-105, below what t 3.0 and the stability rule need.

## DEC-196 · Each broker reader keeps its requests inside the broker's own limits (1.40.4, MW-92)
Source: the owner, 13 Dec 2026: Nifty Bank H4 backfill failed with Upstox UDAPI1148.
- **Rule:** the collector's chunk (1 000 bars) is broker-neutral; a reader whose broker caps the date range per request
  splits it further. Upstox V3: minutes 1-15 one month, minutes above 15 and hours one quarter, days one decade (kept a
  few days inside each limit). Bars from all windows are merged, one per time.
- **Source of the limits:** Upstox Historical Candle Data V3 documentation (checked 13 Dec 2026).

## DEC-197 · Research cost grows with the history, not its square (1.40.5, MW-93)
Source: the owner, 13 Dec 2026: the first full-history EURUSD H1 run did not finish.
- **Rule:** statistics over events are counted once and looked up (path prefixes per fold); formulas keep running
  totals instead of recomputing over all past bars. Any change that re-scans the history per bar or per event needs a
  test at 30 000 rows.
- **Same answers:** checked against the old code (1e-12).
- **Still open:** research runs inside the web server process; a separate low-priority worker is proposed with the
  1 000-instrument rotation (not built).- **Fill latency (same release):** a latency that does not fit `latency_ms` (negative, or over about 24.8 days) is
  stored empty; recording the fill always comes first.

## DEC-198 · The cockpit is a front panel; each subject keeps its home (1.40.6, MW-94)
Source: the owner, 14 Dec 2026: "every features, options, control, settings, configuration haves its original place, but
we operate from many place as convenient"; Part A map.
- **Rule:** a screen that gathers things from several homes shows them and links to each home; it does not grow a second
  copy of a home's logic. Parts B3-B5 move proving formulas to Signals, the Brain into Strategy Studio as a blend option,
  and watches/decisions into Strategies deployments and the Execution decision queue.
- **Rule:** loops inside the web process do the cheapest check first (is there new input?) before any heavy work.
- **Rule:** any row that shows one formula, order or account opens it; no table looks clickable in one place and is dead
  in another.- **Bars research needs stay in the database (same release):** the archive removes only bars of
  `md_bars_archive_max_minutes` or fewer (default 5) after bars_hot_days; M15 and above are never archived by default.

## DEC-199 · Evidence only from bars on their own grid (1.40.7, MW-95)
Source: owner's server, 14 Dec 2026: 6 201 EURUSD H1 bars at :45 beside the :00 backfill; 13 false validations.
- **Rule:** any calculation reads one series per timeframe on one grid (the most common start offset); other broker bars
  are left out on read, never silently mixed. A result that looks impossibly good (t far above any clean run) is treated
  as a data fault first.
- **Rule:** a measured broker clock offset is accepted only near a whole or half hour; otherwise keep the previous one and
  warn. Offsets stated by the source at connect are used as stated.
- **Rule:** when evidence is found to rest on faulty data, the statuses built on it go back to Candidate with a log row;
  a person's Production approval is not changed by a machine.

## DEC-200 · A bar grid is chosen by the market's clock (1.40.8, MW-96)
Source: owner's server, 15 Dec 2026: the live cockpit read the :45 copy because it outnumbered the :00 one in its window.
- **Rule:** session markets use the exchange's session grid; other markets use a start on a whole or half hour (broker
  clocks); counting decides only among those, and only when none exists does the plain count decide.
- **Rule:** a plan computed on data later found faulty is not left approvable; it expires with a stated reason.

## DEC-201 · A plan trades what was measured (1.40.9, MW-97)
Source: owner's server, 15 Dec 2026: TAKE at TP1 55 % on a plan losing 0.03 R a trade.
- **Rule:** the probabilities shown with a plan are measured at the plan's own stop and targets; by default the stop is
  the one research measured. Any other stop (swing, manual) is re-measured before it is offered.
- **Rule:** a TAKE requires the plan's own expected result above `min_plan_r` (default 0 R); otherwise SKIP with the reason.

## DEC-202 · Formula proof lives in Signals; its status travels with the formula (1.41.0, MW-98)
Source: the owner, 14 Dec 2026 ("every feature has its original place, but we operate from many places"); Part A map.
- **Rule:** proving formulas (research runs, statuses, evidence, promotion, settings) has one home, Signals; other screens
  (the cockpit) show the same screens or link to them, never a second implementation.
- **Rule:** wherever a formula is listed for an instrument and timeframe, its measured status is shown with it, from one
  source (`truth_cells` via `/api/cockpit/truth/status`), and opens the same card.

## DEC-203 · Option-chain data belongs to the organisation that read it; exchange rules are shared (1.42.0, MW-99)
Source: the owner, 16 Dec 2026: "still its showing option chain of main admin account, this should not be" and "no option /
control which provider option chain to be view"; then "now fix the above issues".
- **Ownership.** A chain read belongs to the organisation of the account that read it. No organisation sees another's
  reads, live or stored, nor anything derived from them. Re-showing one organisation's broker feed to another would be
  redistribution of exchange data; a shared source is possible later only as an explicitly licensed one (decision D1).
- **Source is a choice.** Per organisation: one account, its stored reads only, or Auto (its own accounts in its chosen
  order, falling back to the next). Fallback never crosses organisations.
- **Freshness is always stated.** LIVE / MARKET CLOSED / STALE with date, provider and account; nothing prices on a stale
  read without the person's explicit choice.
- **Exchange rules are reference data** kept by the platform and readable by all; organisations may add their own.

## DEC-204 · Notifications reach people, codes are for recovery and step-up, sign-in strength is the developer's (1.43.0, MW-100)
Source: the owner, 16 Dec 2026:
- "user connected his telegram and email, all updates about his account goes to their telegram or email … developer need all this control";
- "recommend recovery and step-up only";
- "keep authentication developer control";
- recovery: "immediate with owner or developer approval";
- an installation-wide network gate: "keep it as an option".

Decisions:
- **One organisation per alert.** An alert never reaches another organisation's channels or people.
- **People, not only channels.** A person's own verified Telegram (one platform bot, one-time link) and e-mail receive what
  they choose, for the accounts they may see. Security and critical alerts cannot be switched off; the inbox keeps all.
- **Codes are not a second factor.** The authenticator is the sign-in second factor. E-mail and Telegram codes confirm a
  sensitive action for people without an authenticator, and prove a lost authenticator. The reset itself is an owner's
  or the developer's audited decision, never the person's own.
- **The developer sets the floor.** By default: two-factor for everyone, and developer logins always. Organisations may be
  stricter, never weaker.

## DEC-205 · Proof is a guided page; proven formulas are visible everywhere, voting stays with the library (1.43.1, MW-101)
Source: the owner, 17 Dec 2026: the Formula proof page is "confusing", "cant understand the process is completed or
not", Run gives no click effect; Explain did not show CAMARILLA although it is proven (t 6.8).

Decisions:
- **Pick, run, read.** The proof page asks for nothing typed: an instrument list, timeframe ticks that show stored
  history, a formula choice. A run answers at once, shows progress, refuses a second run and ends with a one-line result.
  Results are grouped by the action they call for; every raw run and cell stays under "advanced".
- **Seeing is not voting.** Explain lists every formula proven on that instrument and timeframe, in or out of the
  library, but the composite counts only the library. A proven formula joins the library only by a risk approver's
  audited add, with the formula's defaults and the research threshold, so the library signal is the one that was proven.

## DEC-206 · A provider test shows its own reason; no 502 behind Cloudflare (1.43.2, MW-102)
Source: the owner, 17 Dec 2026, setting up Zoho Mail: "cant send test", the test box did not look like an input.

Decisions:
- **One test per provider**, next to its settings, with a labelled box and the result beside the button.
- **A refused send is 422 with the reason**, never 502: the public site sits behind Cloudflare, which replaces an
  origin 502/504 with its own page and hides the reason (here, a wrong SMTP password). Other routes that can answer
  502 keep it for now; a sweep is a proposal, not done.

## DEC-207 · A request never waits on its own session; responsiveness is measured and shown (1.43.3, MW-103)
Source: the owner, 17-18 Dec 2026: pages loading slowly; measured live: 17 queries waiting on one session row, API CPU
80-120% from background work, a notification transaction open 20 s.

Decisions:
- **Reading a session takes no lock.** "Last seen" is a convenience: refreshed at most once a minute and skipped when
  another request is refreshing it. Correctness (expiry, idle time-out, status) is read, not written.
- **No network call inside a long transaction.** A sender holds one row for one message, then commits.
- **Measure, then show.** Every API request is timed in memory (never written per request); Infrastructure › Health shows
  request times, the slowest paths, API CPU, database waits and where each background job runs, with the setting that
  moves it off the web API. Heavy background work belongs in its own process when pages slow down (COREI_INTEL_SERVICE,
  COREI_RISK_SERVICE); the API keeps a standby that takes over through the lease.

## DEC-208 · The manual lives with the code, is filtered per person, and is kept current without blocking (1.44.0, MW-104)
Source: the owner, 18 Dec 2026: detailed documents for every left-bar item (architecture, structure, features, options,
controls, settings, configuration, flows, workflows), each operator seeing what belongs to them, always updated — and
"none of the existing should block".

Decisions:
- **One source, in the repository.** Markdown in `docs/manual/`, changed in the same pull request as the code; shown in
  the app (Manual, 📖). Existing design documents stay and are listed.
- **Facts of the code are generated, explanations are written.** Screens and sections, permissions and routes, formulas,
  defaults, jobs and tables come from `scripts/docs_generate.py`; people write purpose, steps, flows and reasons.
- **Filtered on the server.** Audience and permission per page and per block, the same rules as the screens; a page you
  may not read is indistinguishable from a missing one.
- **Never blocking.** No check fails a release because of the manual. Pages behind their code are marked "Review
  pending" (with the changes since) where readers and the developer see them; the next release or a nightly
  documentation run brings them up to date. Readers report wrong or missing parts from any page.
- **Plain and professional.** Point by point, basic first and advanced last, exact button names, a diagram for every flow.

## DEC-209 · What "detailed" means, and thin pages say so (1.45.0, MW-105)
Source: the owner, 22 Dec 2026: the manual is still incomplete; build it in detail.

Decisions:
- **Signals and Signal cockpit are the standard.** Every section: use, controls, meaning of each result, calculation with a
  worked example, steps, common errors. Written from the screen and the code; examples calculated with the platform's code.
- **Depth is measured.** A screen page with a section under 60 words is "Needs detail", never "Up to date". Information
  only: it never blocks a release (DEC-208). Length is a floor, not proof of quality; people still review the text.
- **Limits of the platform are written down** where the operator meets them, not hidden.

## DEC-210 · Recoverability is proved, not assumed; nothing is removed without a separate approval (1.46.0, MW-106)
Source: the 20 Dec 2026 outage (disk full from the WAL archive, PostgreSQL stopped, no alert); the reconciled 1.45.0 flow
audit (OPS-01, OPS-02, OPS-03, L-06); the owner's hand-over rules of 25 Dec 2026; "ok proceed to part 1".

Benchmark (read 25–26 Dec 2026; "documented" = stated in the project's own documentation, not tested by us):

| Reference | What it does exceptionally well | How it achieves that | Evidence | Adopt, adapt or leave out, and why |
|---|---|---|---|---|
| PostgreSQL manual, "Continuous Archiving and Point-in-Time Recovery" | Defines the contract every archive and restore step must keep | Zero exit only on success; refuse to overwrite a stored file; an identical repeat may succeed once the stored copy is safely on disk, a different one must fail; a restore step answers non-zero for a file that is not there; an exit above 125 from the archive step restarts the archiver and is not counted as a failure | Documented (postgresql.org/docs/current/continuous-archiving.html). The abort of a restore on an exit above 125 is observed in our real-cluster test, not stated on that page | **Adopt** exactly. Our writer answers 1 on a refusal so the failure is counted and alerts; our reader answers 150 on damage so the replay stops instead of ending early |
| pgBackRest | Retention worked out from the backup chain; a dry run of expiry; a repository check | Archive older than the oldest kept full backup may expire; `expire --dry-run` shows what would go; `verify` checks the repository | Documented (user guide, Retention; command reference) | **Adopt** the rules: chain-based plan, dry run first, verified backups only. **Leave out** the tool itself for now: a new repository format and restore path on one live host, and it cannot read the mixed plain and compressed archive that exists today |
| Barman | A recovery-window policy with a floor on the number of backups | `retention_policy = RECOVERY WINDOW OF n DAYS`; `minimum_redundancy` refuses to go below a count | Documented (docs.pgbarman.org, Retention policies) | **Adopt** as `WINDOW_DAYS` and `MIN_BACKUPS`, both blockers of the plan |
| WAL-G | A compressed archive pushed file by file | Compresses each file on push | Our reading of its documentation; not re-read this week — to verify before relying on it | **Adapt**: compress per file with the standard library; no cloud dependency |
| healthchecks-style dead-man checks | An alarm that does not depend on the thing watched | The watched side pings; silence or `/fail` raises the alarm | Already used here since 1.14.0 (`COREI_DEADMAN_URL`) | **Adopt** a second check for the host, so the alarm works while PostgreSQL is down |

What none of them gives us, and this release does: Health in the trading application states the **reachable window and the
last proved restore** beside the backups, in plain words, and keeps "archiving is on" apart from "a restore is possible".

Decisions:
- **One small tool, standard library only** (`scripts/corei_recovery.py`), installed where PostgreSQL can read it. It must
  work when the database, the application and the virtual environment are all down. Moving to pgBackRest or Barman later
  stays possible: the archive is ordinary WAL files, plain or gzip, and base backups are ordinary `pg_basebackup` output.
- **Both forms stay readable for good.** The December rescue left `.gz` and plain files side by side; the reader takes
  either, requires two forms of one file to agree, and stops on damage instead of handing back a bad file.
- **Health may say "a restore is possible" only from evidence**: a verified base backup, an unbroken archive after it, a
  report not older than 20 minutes. The archiver counter has its own row and proves only that files leave the database.
- **Two drills, two rows.** The dump restore (1.14.0) proves the nightly dump loads. The restore to a chosen time proves
  the chain. Latest attempt and last good result are always shown apart.
- **Expiry is a report in this release. No delete code exists.** Switching removal on is a separate owner approval after
  a good drill and a reviewed report. Until then the archive only grows — the plan says how fast and when the disk fills.
- **A platform update never changes a PostgreSQL setting.** The owner runs `recovery-setup.sh` step by step. The archive
  switch is `ALTER SYSTEM` + reload, never a restart; the earlier step is saved first and put back if the proof fails.
- **Base backups by the daily job are off until the owner turns them on** (they load the disk and need room).
- **A step that reports its own error has failed.** The nightly run exits non-zero; "not set up" is its own state.
- **Problems are told once** (start, worse, reminder, recovered), from one table, by a stable key.
- **One backup at a time across processes**: a PostgreSQL session lock, released if the holder dies. No lock file to go stale.
- **Catch-up covers the backup and its off-site copy only.** The market-data archive step already catches up by itself
  on the next night; running the whole nightly job during market hours was left out.
- **Disk levels 80 % / 90 %, window 7 days, 2 backups, late after 26 hours** are planning values in settings, the owner's to change.

Not decided here (owner): switching expiry on; base backups and the archive off-site; collection-plan resume (L-01);
whether the collector's own hourly disk warning should join the "once" rule.

## DEC-211 · One admission contract for every way a plan becomes an order (1.47.0, MW-107)
Source: the reconciled 1.45.0 flow audit (SG-01, SG-02, SG-03, RK-01, EX-01, EX-07, EX-09, D11 common part); the owner's
hand-over, Part 2; "lets proceed to part 2" (26 Dec 2026).

Benchmark (practice read from published rules and documentation; "documented" = stated there, not tested by us):

| Reference | What it does exceptionally well | How it achieves that | Evidence | Adopt, adapt or leave out, and why |
|---|---|---|---|---|
| SEC Rule 15c3-5 (market access) | Pre-trade controls sit at the last point before the market | Risk controls applied on a pre-trade basis, under the direct and exclusive control of the broker-dealer with market access | Documented (17 CFR 240.15c3-5 and the SEC's and FINRA's guidance on it, read 26 Dec 2026); a US rule for broker-dealers, used here as a design reference, not as a claim that it applies to us | **Adopt** the principle: the limit is read again at the moment of sending, not only at approval |
| FIX protocol order state model | One life per order, with pending states and explicit time in force | ExpireTime / TimeInForce are fields of the order; an uncertain order is queried, never resent | Documented (FIX Trading Community specification) | **Adopt**: lifetime is an order field (`good_till`) separate from the plan's validity; UNKNOWN stays a look-up |
| Exchange and broker OMS practice ("staged" orders, four-eyes release) | A released order is re-validated at release | Staged orders carry their terms; release runs the pre-trade checks again | Our inference from vendor documentation; to verify against one named OMS before relying on it | **Adopt** as `execution.recheck` under the order lock |
| TradingView / broker alert-to-order tools | Simple "signal → order" flow | The alert carries the order terms at the time it fires | Observed in public product documentation | **Leave out** their weakness: an alert that fires late is sent as it is. Here age, validity and the watch revision are checked |

Decisions:
- **One function admits a plan** (`cockpit.admit`) for manual approval and for Auto. A second path with fewer checks is a defect.
- **Lock order: the watch, then the decision.** An edit of the watch and an approval cannot interleave.
- **A plan is made for a named account, book, instrument and watch revision.** It is placed for those or not at all. A
  material edit supersedes; a pause holds. Mode changes are not material.
- **Final and not final refusals differ.** Validity and bar age close the plan (Expired); a changed watch closes it
  (Superseded); price, spread, market hours, events and a paused watch leave it open — it may pass later inside its validity.
- **A person's button evaluates; it never places.** Placing by a person is the Approve action, with a reason.
- **Bar age uses the clock only to measure age.** The decision itself is made on the closed bar (unchanged).
- **The dispatch recheck is the admission check with phase DISPATCH**, not a second rule set. The order's own reservation
  is excluded; only orders-per-minute and seconds-between-trades are not repeated (the order used them at admission).
- **Rejected, not held, at dispatch.** An order that fails the recheck is REJECTED with the reason; it is not parked to
  try again later with stale terms. The plan or the person can place a new one.
- **A working broker order past its end is cancelled at the broker; the final state comes from the broker.** A fill that
  arrives first still counts.
- **History is append-only and in the same transaction as the change.**
- **Planning values are settings**: `max_bar_age` 2, `order_lifetime` PLAN, `valuation_max_age_min` 60, `valuation_stale` WARN.
- **Permission is part of the one check**, for the approver and for the person an Auto watch acts for (its last editor).
  A permission refusal leaves the plan open: another permitted person may approve. The order engine asks again per leg.
- **An old valuation is said, and refused only by choice.** The error from a stale price behind a book's equity is the
  drift of its open P&L, small against equity; refusing by default would stop a multi-market book whenever one of its
  markets is closed. The owner can set REFUSE.
- **A position limit offers the room left in that book**, not the whole limit. The order engine's risk check remains the authority.
- **The plan's history follows its orders** after placing: refused at sending, ended with the lifetime.

Kept as they were: every watch mode, both order modes, the Shown/Pending/Placed states and lists, saved decisions, the
strategy runtime's own checks and wording, four-eyes on LIVE, kill switches, the UNKNOWN look-up.

Not decided here (owner): a gate before Paper; tying the two Retail/Professional/Institutional policies together; any
change to what votes in the composite (DEC-205).

## DEC-212 · A row the database refuses is set aside, never retried for ever (1.47.1, MW-108)

Context: the collector saved one second of prices, bars, quality, events and status as one write and, on any failure,
kept everything and tried again a second later. That is right for a database that is away and wrong for a row the
database will never take: on 27 Dec 2026 one event of an unlisted kind turned it into a loop that wrote and undid a
growing backlog 12,641 times, filled the disk through the recovery archive and stopped the database.

Decided:
- **Two kinds of failure.** "Refused" (the database took the write and rejected its content: HTTP 409/422 from
  `config_store.transaction`) and "away" (everything else). Away is retried with pauses of 2 to 60 seconds and loses
  nothing. Refused is isolated: part by part, then row by row; the refused rows are set aside in a file, counted and
  reported; everything else is saved in the same second.
- **Events are isolated inside the write** with a savepoint each, and a refused event is itself recorded as an ERROR
  event, so the common case costs no second try.
- **Prices are not copied when set aside**: the journal is their record (DEC for the journal stands).
- **The list of event kinds is checked against the code by a fixture**, because the database rule and the code live in
  two places and drifted once.
- **The writer thread survives any error.**

Comparable practice: stream consumers that separate transient from permanent failures and park permanent ones in a
dead-letter store instead of blocking the stream (Kafka Connect error tolerance with a dead-letter queue; AWS SQS
redrive after a maximum receive count), and capped exponential backoff for transient failures. Adopted: the two classes,
the parked rows with their reason, the capped backoff. Left out: a queue product (out of scope for the mini platform; a
file per day under the market-data folder gives the same evidence).

Not decided here (owner): removing the archive files the burst left (about 22 GB), which needs a new verified base
backup first and a release that can remove archive files.

## DEC-213 · Entries, the stop after TP1, evidence for manual closes, and account scope in the database (1.48.0, MW-109)

Context (audit EX-02, EX-04, EX-05, EX-06, AC-01, AC-03): a plan with two targets placed two orders into one position
that kept one stop and one target; TP1 was read from a bar and nothing was moved; a refusal could read as a success; an
uncertain order could be closed with a reason alone; a member limited to named accounts received the whole organisation.

Decided:
- **A position's entries are legs; legs follow fills and never lead them.** A reduction goes to the entry its order
  names, otherwise to the oldest. The position keeps its quantity; legs only say whose it is. Legs are kept for every
  mode; COREI acts on them only where it holds the protection itself.
- **TP1 is complete when fills say so.** The step for the open entry is recorded before any broker is asked, with a
  unique key per plan and entry: at most once, across restarts and repeated callbacks. Unsupported, refused and
  unanswered are three different visible outcomes; none is retried by itself.
- **Break-even basis is a setting** (`ENTRY` default, `ENTRY_PLUS_COSTS`), and moving at all is a setting (`MOVE`
  default, `ALERT` = the behaviour before). The owner had not chosen; both stay available.
- **The stop never moves to a worse place**, and the engine's existing amendment is the only broker path used.
- **One outcome word per order**, derived from the order's state in one function.
- **Evidence is required to close an uncertain order by hand, or the named reason none exists.** The record is
  append-only. A late fill reopens the same order for one step (UNKNOWN) and is booked there; the first conclusion is
  never rewritten.
- **Account scope is a row rule, not a filter per screen.** RESTRICTIVE beside the organisation rule, so it can only
  narrow. The order engine is the one place that lifts it, after the person's right to the account is checked, because
  the risk authority must see the whole organisation.
- **Buttons ask the server's own check** for the screens of this part; the broad role flags remain the fallback.

Comparable practice (sources read 30 Dec 2026):

| Reference | What it does well | How | Evidence | Adopt, adapt or leave out |
|---|---|---|---|---|
| Interactive Brokers, OCA groups | A partial fill reduces the other orders of the group by the filled quantity, with overfill protection | Order attribute `OcaType`; one order routed at a time when protection is on | IBKR FAQ "How is a partial fill for a bracket order handled in TWS?"; TWS API "OCA Types" (vendor documentation) | Adopted: exits reduce by filled quantity and the worker never sells more than is held. Left out: broker-side groups (COREI's legs are its own record) |
| MetaTrader 5 | The stop and target of an open position can be changed by its own trade operation | `TRADE_ACTION_SLTP` on the position ticket | MQL5 reference "Trade Operation Types", "MqlTradeRequest" (vendor documentation) | Adapted: the capability exists at the broker; COREI's bridge has no such action yet, so MT5 gets a manual step. Proposal: add the bridge action |
| PostgreSQL row security | A restrictive policy is combined with AND, so it can only narrow what permissive policies allow | `CREATE POLICY … AS RESTRICTIVE`; superusers and BYPASSRLS roles are exempt | PostgreSQL manual, "Row Security Policies" and `CREATE POLICY` (primary documentation) | Adopted as the account rule. Consequence kept in mind: the application role must stay a non-superuser, as the organisation rule already requires |
| FIX order model (used since DEC-211) | An order's outcome can stay unknown and late executions are reported against the original order | `OrdStatus`, execution reports keyed by the order's own ids | FIX Trading Community specification (standard); inference for the late-fill handling | Adopted: a late fill lands on the original order, never a new one |

Kept as they were: every order state and transition, the look-up of Unknown orders, four-eyes on LIVE, kill switches,
position-level protection for positions without legs, the classic account scope, all broad role flags elsewhere.

Not decided here (owner): an MT5 bridge action for a filled position's stop; whether view-only delegates should read
orders of their accounts; per-button permissions on the remaining screens (Part 7).

## DEC-214 · A gate judges one exact candidate on its own measured records; one readiness answer for every screen (1.49.0, MW-110)

Context (audit ADD-01, ADD-02, N7, D3, D8, D9, D10, T2, T3, T4, T6, T9, T12): the stage gates read the first record of
the strategy they found, whatever its version, account or timeframe; G4 counted calendar days and passed with decay
and health never measured; three screens gave three next steps; a stored result did not say what it had judged.

Decided:
- **The candidate is explicit.** Research gates judge the latest version that is not retired; promotion gates the
  latest approved version; a version named on the case wins. The rule that chose it is shown and stored.
- **Evidence belongs to a version.** A backtest, robustness run, Paper run or Pilot run of another version is not
  evidence of this one. The check names whose record exists instead of passing or failing silently.
- **A Paper record is measured, not aged.** Active days come from a ledger written when a closed bar is evaluated.
  Closed trades and the result after costs come from the portfolio's own formula, so there is one net figure in the
  platform. A figure that does not exist is "not measured".
- **The owner's three open choices were taken as defaults and stay settings or actions:** an active Paper day = a day
  with an evaluated closed bar of a running deployment; the closed sample = `paper_trades` per mode with the numbers
  the evidence profile already uses (5, 10, 30), kept as the gates' own value so the two policies are not tied; with
  two Paper runs, the one named on the case, otherwise "Paper evidence incomplete".
- **Decay is required per mode** (`paper_require_decay`: off in retail, on elsewhere), because retail's sample can be
  smaller than the decay test needs.
- **A losing record is "Review paper results" even when the sample is short**; an incomplete record without a bad
  measurement is "Paper evidence incomplete". The run's own state (proposed, active, paused) is shown beside it.
- **Readiness is computed, not stored**, from the same function the gate uses; the stored gate results are history
  with five readable states. A label never moves a case.
- **Waivers are scoped to the version from now on**; earlier waivers keep their scope (nothing is withdrawn).
- **No new gate before Paper, no change to approval or activation rules, the two policies stay separate** (owner
  decisions outside this part).

Comparable practice (sources read 1 Jan 2027):

| Reference | What it does well | How | Evidence | Adopt, adapt or leave out |
|---|---|---|---|---|
| MLflow Model Registry | A promotion always points at one identified version with its lineage | Each version is linked to the run that produced it; a mutable alias such as `champion` names the version in use | mlflow.org documentation "Model Registry" (primary; behaviour not tested here) | Adopted: candidate version with its own records; a person can name it. Left out: free-form aliases (the case stage already names the step) |
| EU RTS 6 (Delegated Regulation 2017/589) | Testing is repeated before a material update is deployed, and each material change records when, who made it, who approved it and what changed | Articles 5 to 11 | legislation.gov.uk and FCA Handbook text (primary) | Adopted: a new version is a new candidate and earlier results expire; the stored result names version, evaluator and time |
| US supervisory guidance on model risk (SR 11-7; replaced on 17 Apr 2026 by SR 26-2 per EY and IBM summaries) | Monitoring continues after approval and compares outputs with actual outcomes | "Ongoing monitoring" and "outcomes analysis" | federalreserve.gov SR 11-7 (primary); the replacement is reported by secondary sources and was not read | Adapted: the Paper record is an outcomes check (result after costs, decay against the evidence backtest) |
| COREI's own Part 2 and Part 3 | A plan and an order carry the identity they were decided for and are re-checked at the protected action | Plan identity (DEC-211), evidence for manual closes (DEC-213) | This repository | Adopted: gates are evaluated again at the move, for the same candidate |

Kept as they were: the seven gates, their thresholds and their waivers; the case stages and who may move them; version
approval by the evidence profile; deployment activation and its blockers; four-eyes; `enforce_live_gates`; every
screen, tab and setting.

Not decided here (owner): a gate before Paper; tying the two policies; whether an active day should follow the
exchange's session date instead of UTC (Part 6 defines one "today"); whether G5 should also need closed trades.

## DEC-215 · A disk pause is undone by a person in one audited step; exact button checks extend by verified mapping only (1.50.0, MW-111)

Context (audit L-01, AC-03): the disk guard paused research and monitoring plans and nothing listed or resumed them;
buttons outside the three screens of Part 3 still followed two broad role flags.

Decided:
- **Resume is an explicit act, never automatic** (owner's standing rule on automatic resumption). The preview and the
  action read the same rows; the action re-reads them under a lock, so a plan changed in between is left alone.
- **The guard's own mark identifies its plans** (its reason text and `updated_by = collector`). A person's later
  change removes the mark, so a deliberate pause is never undone.
- **No resume at or above the pause level.** It would be undone within seconds and would write audit noise.
- **A control is converted to the exact check only when its route is verified**: one request behind the control, one
  declared route, and the route's classic roles agree with the flag it replaces; each conversion was read by hand
  (two automatic matches were wrong and were corrected). Everything else keeps the broad flag until each role can be
  signed in and qualified (Part 7).
- **A fixture guards the list**: a control that names an undeclared route fails the build.

Comparable practice: PostgreSQL and most job schedulers separate "paused by the system" from "paused by an operator"
(for example Kubernetes' suspended CronJobs versus failed jobs; vendor documentation, not tested here). Adopted: the
two causes are told apart and only the system's own pause is offered for bulk resume.

Kept as they were: the disk guard and its levels (`md_disk_warn_pct`, `md_disk_pause_pct`), single-plan start and
pause, four-eyes for LIVE trading feeds, every role flag as the fallback.

Not decided here (owner): automatic resume below the warning level (the audit's first suggestion).

