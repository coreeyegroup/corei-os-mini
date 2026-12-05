# MT5 terminal bridge — fallback route to MetaTrader 5

> **Since 0.38.0 (DEC-69):** each MT5 account has ordered *routes* with automatic failover — Windows VPS, Windows PC
> (SSH tunnel), Docker, EA push, Direct SDK. Set up a Windows machine with
> `connectors/mt5-bridge/windows/setup-corei-bridge.ps1` (below), then add the route in Setup › the account ›
> *Connection routes · failover*. The manual steps in section A remain valid.

## Recommended: bridge nodes (no fingerprint or token to copy)

1. COREI › Setup › Bridge nodes › **Connect a Windows machine**: a name (e.g. `vps-london`), where it runs and how
   COREI reaches it (Direct for a VPS with a public IP, Tunnel for a PC behind a router). COREI shows two lines and a
   one-time code (60 minutes, single use).
2. On the Windows machine (the broker's MT5 terminal installed and logged in once by hand), PowerShell as
   Administrator, paste the two lines. They create `C:\corei-setup`, download `install-corei-bridge.ps1`, and run it:
   Python, the MetaTrader5 package, the bridge 0.42.0 in `C:\corei-bridge\<name>`, the task that keeps it running,
   clock sync, the firewall open to COREI only (or the outgoing tunnel), then registration with COREI.
3. COREI shows the node green (round trip, clock difference, terminal pool). **Use for accounts** adds it as a route to
   the accounts you choose, or tick *Default for new MT5 accounts*.

Update a node: the node shows *Update steps* when a newer bridge is out (one line, keeps certificate and token).
Tunnel mode needs, once, on the COREI server: `sudo bash scripts/enable-bridge-tunnels.sh` (a no-shell user whose keys
COREI manages; each key may only open its own 127.0.0.1 port). The machine opens SSH (port 22) to the COREI server: if
the site's name goes through Cloudflare (it resolves to 104.16–104.31, 172.64–172.71 or 162.158–162.159), SSH cannot
pass, so set `COREI_TUNNEL_HOST` (the server's public IP or a DNS-only name) in `/etc/corei-os-mini/workstation.env`
and redeploy before making the enrolment code (1.12.1).

The manual procedure below still works (and is what the installer runs).

## Windows set-up in one run (VPS or PC)

1. Install the broker's MT5 terminal and log in to the account once by hand.
2. From COREI (routes panel › *How to set up each route*) download `setup-corei-bridge.ps1` and `corei_mt5_bridge.py`
   into one folder.
3. PowerShell as Administrator in that folder:
   - **VPS with a public IP:** `powershell -ExecutionPolicy Bypass -File setup-corei-bridge.ps1 -Name <account> -Mode Direct -CoreiIp <COREI server IP>`
     — port 9443 opens to COREI's IP only (also allow it in the VPS provider's firewall).
   - **PC (or VPS) without an open port:** `… -Mode Tunnel -SshTarget <user>@<COREI server> -TunnelPort 9450` — it prints
     one line to add to `~/.ssh/authorized_keys` on the COREI server (the key may only open that one tunnel), then
     start the task it names. COREI then reaches the bridge at `127.0.0.1:9450`.
4. The script prints host, port, fingerprint and token: Setup › the account › *Add route* › Terminal bridge, then
   *Enter token*, then *Test*.
5. Several accounts at once: nothing more to do. The bridge runs with `--terminals-root`, so for each login COREI
   sends it makes a portable copy of the installed terminal (once, `C:\corei-bridge\<name>\terminals\<login>`) and a
   worker process for it; every account gets the same host, port, fingerprint and token as its route. The installed
   terminal is only the template (log it in once so it has the server list).
   Clock: the script sets Windows time sync; COREI also measures the bridge machine's clock against its own from the
   heartbeats, corrects latency by the skew and warns (event *clock skew*) when it is more than 0.5 s.
6. Sign the Windows user in automatically after a reboot (the terminal needs a desktop session).

> Since 0.24.0 (DEC-55) the direct SDK, kept current on its update subscription, is the primary MT5 method; use this bridge for a broker the SDK has not caught up with.

**Why.** COREI's first MT5 route (`connectors/mt5-direct-check`, the licensed mtapi SDK) speaks MetaQuotes'
private server protocol itself. MetaQuotes changes that protocol with every MT5 build, and brokers move to
new builds within weeks. On 12–13 Nov 2026 both MetaQuotes-Demo and VTMarkets-Live 3 accepted the login and
then answered in a protocol the SDK could not read. That will happen again after every MT5 release, and only
the SDK vendor can fix it.

The official MT5 **terminal** never has this problem: MetaQuotes updates it with the protocol. MetaQuotes also
publishes the **MetaTrader5 Python package**, which talks to a running terminal and gives ticks, bars, symbols,
account state — and, later, orders. The bridge (`connectors/mt5-bridge/corei_mt5_bridge.py`) sits next to the
terminal and lets COREI use it over one TLS connection. COREI's collector, journal, quality scoring, bars and
archive are unchanged: the bridge speaks the same line protocol as the direct reader.

```
COREI (Ubuntu) ──TLS, pinned cert + token──▶ corei_mt5_bridge.py ──MetaTrader5 package──▶ MT5 terminal ──▶ broker
```

The password travels once per session, over TLS, from COREI's encrypted store to the terminal. The bridge
machine stores no password and no token in COREI's name: its own token file is the shared secret.

## Where to run the terminal

| Option | When | Notes |
| --- | --- | --- |
| **A. Windows VPS** (recommended) | Production | Any small Windows Server/Windows 11 VPS; many brokers give one free for active accounts. Nothing else runs there. |
| **B. Wine on the COREI Ubuntu server** | Test, single account | MetaQuotes supports MT5 under Wine; the Python package needs a Windows Python inside Wine. Works, fiddlier to keep up. |

One terminal holds one broker login at a time. One bridge serves one terminal. For several accounts streaming
at once, install the terminal in *portable mode* in several folders and run one bridge per folder on its own
port (`--terminal <folder>\terminal64.exe --port 9444`, and so on).

## A. Windows VPS, step by step

1. **Install the broker's MT5 terminal** (download from the broker; e.g. VT Markets, IC Markets) and log in
   once by hand with the account's login, password and server. Confirm it shows prices. Leave it installed;
   the bridge starts it when needed.
2. **Install Python 3.11 or 3.12, 64-bit** from python.org (tick *Add python.exe to PATH*).
3. In PowerShell:
   ```
   pip install MetaTrader5
   mkdir C:\corei-bridge
   ```
   Copy `connectors/mt5-bridge/corei_mt5_bridge.py` from the repository into `C:\corei-bridge\`
   (and `openssl.exe` must be on the PATH — Git for Windows provides it, or install OpenSSL).
4. **First run**, in `C:\corei-bridge`:
   ```
   python corei_mt5_bridge.py --terminal "C:\Program Files\MetaTrader 5\terminal64.exe" --port 9443
   ```
   It prints:
   - `Certificate fingerprint (SHA-256): AB:CD:…` — copy it;
   - `Token file: C:\corei-bridge\corei-bridge.token` — open the file and copy its contents.
   Keep the window open for now.
5. **Firewall:** allow inbound TCP 9443 **from COREI's server IP only** (Windows Defender Firewall › Inbound
   rules › New rule › Port 9443 › Scope: remote IP = COREI's outbound IP, shown on Setup › Overview).
6. **Keep it running:** Task Scheduler › Create task › *Run only when user is logged on* (the terminal needs a
   desktop session) › Trigger *At log on* › Action `python C:\corei-bridge\corei_mt5_bridge.py --terminal "…\terminal64.exe" --port 9443`
   › Settings: *If the task fails, restart every 1 minute*. Set the VPS to log the user on automatically.

## B. Wine on the COREI server (test)

```
sudo dpkg --add-architecture i386 && sudo apt update && sudo apt install -y wine64 wine32 winetricks
wget https://download.mql5.com/cdn/web/metaquotes.software.corp/mt5/mt5ubuntu.sh && bash mt5ubuntu.sh   # MetaQuotes' installer
```
Then install a **Windows** Python inside Wine (`wine python-3.12.x-amd64.exe /quiet InstallAllUsers=1 PrependPath=1`),
`wine pip install MetaTrader5`, log the terminal in once (`wine ~/.mt5/drive_c/Program\ Files/MetaTrader\ 5/terminal64.exe`),
and run the bridge with `wine python corei_mt5_bridge.py --bind 127.0.0.1 --port 9443 --terminal "C:\\Program Files\\MetaTrader 5\\terminal64.exe"`.
Bridge host in COREI is then `127.0.0.1`. The terminal needs an X session (Xvfb is enough): `xvfb-run -a wine …`.

## C. In COREI

**New account:** Setup › Connectivity › MetaTrader 5 › the broker’s server › **Add account** (or Accounts › **Add MT5 account**). Fill in broker, login, password, server as
usual. Under *How COREI reaches it* choose **MT5 terminal bridge (fallback)** and enter:

| Field | Value |
| --- | --- |
| Bridge host | the VPS's DNS name or IP (`127.0.0.1` for Wine on the same server) |
| Bridge port | `9443` |
| Certificate fingerprint | as printed by the bridge (32 pairs, colon-separated) |
| Bridge token | contents of `corei-bridge.token` |

**Existing connection:** open it (Setup › Connectivity › the server › Open record), set *Connection method* to
**MT5 terminal bridge**, fill in host, port and fingerprint, save; then *Credential* › **Terminal bridge token**.

Then open the account and click **Log in and read now**. Margin mode, leverage, group, symbol specifications
and the server clock come from the terminal. Add a plan under Market data › Plans; the collector streams
through the bridge and measures the broker's clock from the first tick.

## What each error means

| Shown on the account | Meaning | Fix |
| --- | --- | --- |
| MT5 terminal bridge not reachable | TCP connection to host:port failed | bridge not running, firewall, wrong host |
| MT5 terminal bridge certificate changed | the certificate at that address is not the pinned one | reinstalled bridge → copy the new fingerprint; otherwise investigate |
| MT5 terminal bridge token refused | token on the connection ≠ `corei-bridge.token` | save the current token |
| MT5 terminal could not log in | the terminal rejected login/password/server | log in by hand in the terminal; it shows the broker's message |
| Broker refused the login (…) | the broker rejected the account | wrong password, disabled account, wrong server |

## Security

- TLS 1.2+ with the bridge's self-signed certificate pinned by fingerprint: no CA, no MITM.
- A 256-bit random token in `corei-bridge.token` (file mode 600); COREI stores it encrypted, write-only.
- The firewall rule limits the port to COREI's IP. Never expose the bridge to the whole internet.
- The bridge logs connection times and peers only; it never prints a password or token.

## Limits today

- Market data and account reads. Order sending through the terminal (`order_send`) is the planned order
  adapter for stage 7; nothing sends yet.
- One login per terminal at a time; `symbol_info_tick` polling every 200 ms gives every tick for liquid
  symbols (the package returns all ticks since the last one, not just the latest).

## Many accounts (100+): the terminal pool

An MT5 terminal holds one login at a time, so the bridge does not try to keep one terminal open per account:

1. **Market data once per broker server.** Every account on the same server sees the same prices, so one login
   per server collects them (Market data › plans on that account). Other accounts of that server need no feed.
2. **A pool for account reads.** Bridge 0.41.0 runs `--terminals-root` with `--max-terminals N` (set-up script
   `-MaxTerminals`, default 20). A login is opened in a portable terminal copy when it is first used; when the pool is
   full, the least-recently-used terminal that is not streaming is closed to make room. A terminal that streams market
   data is never closed; if every slot streams, the bridge answers `BRIDGE_FULL` (raise N or add a node).
3. **Dedicated terminals only for trading accounts** (stage 7), so orders never wait for a pool slot.
4. **More capacity = more bridge nodes.** Each Windows VPS or server runs its own bridge and pool; add it in COREI as
   another route. Size by memory: a terminal uses roughly 150–300 MB, so a 16 GB server holds about 40–60, a 32 GB
   one about 100. The "5–7 terminals" limit is the size of a small VPS, not of MT5.
5. **Hundreds of trading accounts** at one broker: ask the broker for its Manager / Gateway API (one connection for
   all accounts), or license an MT5 protocol API. Both need the broker's or vendor's agreement.

## Orders through the bridge (0.43.0)

Two one-shot modes beside *session* and *stream* (same TLS, token and login line; COREI sends the **master** password):

| Mode | Request | Reply |
|---|---|---|
| `trade` | `action`: `check` (MT5 order_check), `send`, `cancel` (by tag or ticket), `modify` (pending price, SL/TP), `sltp` (a position's SL/TP), `close` (one position by ticket); `order`: tag, symbol, side, volume, type (MARKET / LIMIT / STOP), price, sl, tp, time in force, magic, deviation | `results`: one per MetaTrader request — retcode, ok, text, deal, order, volume, price, bid, ask |
| `book` | optional `tag`, `days` | money, positions, working orders, deals (buys and sells), and everything carrying the tag |

- The tag (20 characters of COREI's client order ID) goes in the MT5 comment. Before *send* the bridge looks for it in
  open orders, positions and 7 days of history; if found it answers `duplicate` with what it found and sends nothing.
- Hedging accounts: a COREI order is net — it first closes COREI's opposite positions (magic number) by ticket, oldest
  first, and opens only the rest.
- A terminal already streaming the same login is reused; an investor session is upgraded with the master password. A
  terminal busy with another login answers `TERMINAL_BUSY` (use a terminal pool) — nothing is sent.
- Refusals before sending (`failed`, `sent: false`): token, login, `TRADING_NOT_ALLOWED`, `TERMINAL_ALGO_TRADING_OFF`,
  `SYMBOL_UNKNOWN`. COREI treats these as *not sent*; a connection that drops after the request was written is *unknown*
  and is looked up by tag, never re-sent.

## Money rows in the book (0.44.0)

The *book* reply now carries every deal of the period, each with `kind`: `TRADE` for buys and sells, or the money row
it is — `BALANCE` (deposit or withdrawal), `CREDIT`, `CHARGE`, `CORRECTION`, `BONUS`, `COMMISSION`, `INTEREST`,
`DIVIDEND`, `TAX`, `CANCELED`, `OTHER`. `side` is set only on trades. Earlier bridges dropped the money rows, so COREI
could not explain the account balance; COREI 1.12.0 uses them for the cash reconciliation and never treats them as
trades. Install the 0.44.0 bridge on the terminal host (the update script, as for 0.43) — the Bridge nodes screen
shows an older bridge as out of date. With an older bridge the cash check still runs but every deposit or charge
appears as a balance difference until it is recorded under Post-trade › Cash ledger.

Bridge 0.44.1: a connection opened and closed with no request (the terminal pool's readiness probe of a new worker)
is closed quietly; 0.44.0 logged it as `KeyError: 'login'`, which was harmless.
