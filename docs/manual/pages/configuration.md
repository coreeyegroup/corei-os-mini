---
id: page-configuration
title: Setup
group: Pages
view: Configuration
audience: everyone
order: 31
code: [ui/src/Configuration.tsx, ui/src/OperatePath.tsx, ui/src/SetupHome.tsx, backend/src/corei_os_mini/config_api.py]
updated: 1.44.0
summary: Everything the stages stand on: providers, servers, accounts, instruments, mappings, order sending, alerts, approvals, audit.
---
# Setup

> Everything the stages stand on: providers, servers, accounts, instruments, mappings, order sending, alerts, approvals, audit.

## At a glance {#glance}

Setup answers **"what is connected, is it ready to trade, and who may send orders?"**

```flow
Provider|broker, exchange -> Server|connection -> Account|login -> Instruments|symbol mappings -> Readiness|can trade? -> Order sending|on/off
```

- **Left bar:** Setup · open it: [Setup](app:Configuration)
- **📖** in the top bar opens this page at the section you are on.

## Who sees what {#who}

Administrators set up; everyone reads readiness. **Platform mode**, **Database**, **Users** and **Gates** are for the platform team.

## Structure {#structure}

The sections of this screen as they are on screen now (✓ described on this page, or not yet):

:::sections
:::

## Sections {#sections}

### Operate path {#operate}
One list from an empty installation to a reconciled trade: the mode, set-up, deploy, run, first order, first fill, reconciled — the next step marked

### Setup path {#guide}
The steps from nothing to a first trade, per track (Paper, DEMO, LIVE): checked from your real data, with what to do next

### Gates & overrides {#gates}
How strictly each step holds actions (off · warn · soft · supervised · hard), scoped time-boxed overrides, the setup report

### Paper accounts {#paper}
Simulated accounts, each with its own currency, amount, markets and costs; any strategy; nothing reaches a broker

### FX rates {#fx}
Rates entered by a person, used only when no collected pair converts a currency

### Readiness per account {#health}
Can each account collect data and trade right now; what to set up next

### Connectivity {#brokers}
Provider › account › server. Select a level to add the next one

### Providers {#providers}
Step 1 · who you deal with: broker, exchange, ECN, feed … legal entity, regulator, contacts, exposure

### Accounts {#accounts}
Step 2 · the accounts you hold at each provider: login, credentials, permission, the server each uses, readiness

### Servers {#connections}
Step 3 · where accounts connect: MT5 servers in use, FIX sessions, APIs — environment, addresses, clock, order limits

### Bridge nodes {#bridges}
Windows machines (VPS, PC) running the COREI MT5 bridge: connect one with a one-time code, then use it for any number of accounts

### Account groups {#groups}
Named sets of accounts, e.g. a desk or a client book

### Instruments {#instruments}
Canonical instruments and contract specifications

### Symbol mappings {#mappings}
Broker symbol for each instrument on a connection

### Strategies {#strategies}
Strategy rules and their approved versions

### Deployments {#deployments}
Which strategy version trades which instrument on which account, and from which data source

### Approvals {#approvals}
LIVE changes waiting for a second person (four-eyes)

### Reference data {#reference}
Markets, closed days, corporate actions and versioned fee schedules

### Provider capabilities {#capabilities}
What each broker adapter supports: orders, amendments, depth, rates, regulatory rules

### Readiness evidence {#evidence}
What each readiness claim rests on (not the strategy evidence of an approval): test runs, drills, DEMO runs and reviews per gap ID

### Order sending {#controls}
Firm-wide switch per environment, and control policies

### Alerts {#alerts}
E-mail, Telegram and webhook notifications

### Users {#users}
Who can sign in and what each role may do

### Integrations {#integrations}
CORE-AI, n8n and other applications: connections, API keys, permissions, webhooks, usage, API explorer

### Platform mode {#mode}
Development (build and test) or Production (real trading): gates, LIVE, passwords, test data reset

### Audit log {#audit}
Every configuration and control change

### Database {#database}
Every table: add, edit and delete rows; add, change and drop columns; create and drop tables (Administrator; reason and password; audited)

## Workflows {#workflows}

### Connect a broker account {#connect}
1. Open **Setup › Connectivity** and add the provider (MT5, Upstox, …) if it is not there.
2. Add the **server** (MT5 server, or API), then the **account** (login; the password is stored encrypted, never shown).
3. Open **Readiness per account**: each check must be green before trading.

### Switch real order sending on or off {#order-sending}
1. Open **Setup › Order sending**.
2. Switch it with a reason. Paper trading is never affected.

:::warn
Order sending lets COREI send **real** orders to brokers. Live accounts also need risk limits and, where configured, a
second person's approval for each live order.
:::

## How it works {#how}

- Every change here is audited; approvals with four-eyes wait in **Approvals**.
- Readiness collects the evidence each account needs (connection, data, limits, tests) — see **Readiness evidence**.

## Related {#related}

- [page-access](manual:page-access)
- [page-risk](manual:page-risk)
