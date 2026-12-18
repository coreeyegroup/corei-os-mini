---
id: start-here
title: Start here
group: Start
audience: everyone
order: 1
code: [ui/src/App.tsx, ui/src/layout.ts]
updated: 1.44.0
summary: What COREI is, how the screens fit together, and how to use this manual.
---
# Start here

> COREI-OS-MINI is a trading workstation that turns market data into controlled trades — and shows, at every step,
> why it did what it did. This manual is the **source of truth**: if the manual and your memory disagree, trust the manual;
> if the manual and the screen disagree, trust the screen and press **Report wrong or missing**.

## What COREI does, in one picture {#picture}

```flow
title: Eight stages, one direction (data flows left to right)
1 Market data|prices, bars, quality -> 2 Intelligence|regimes, screens -> 3 Signals|is there a trade? -> 4 Strategies|which rules, proven?
5 Risk|allowed? how big? -> 7 Execution|orders to the broker -> 6 Portfolio|positions, P&L -> 8 Post-trade|does it match the broker?
```

Around the eight stages:

- **Setup** (left bar: *Setup*) — brokers, servers, accounts, instruments: what every stage stands on.
- **Access** — who you are, which organisation you act for, and what you may do.
- **Monitor, System, Manual** — health of the platform, the server, and this manual.

## How the screen is laid out {#layout}

```tree
Top bar ── menu · Go to anything (Ctrl K) · status · 📖 Manual for this page · organisation · notifications
Left bar ── one icon per area (Home, Command, Workspaces · the eight stages · Monitor · Setup, Access, System · Manual)
Side list ── the sections of the area you opened, grouped: Overview · Work · Monitor · Configure
Main area ── the section you chose; tabs across the top; ⤢ alone · ↗ new tab · ⧉ new window
Bottom panel ── Problems · Events · Journal · Activity
```

- **ⓘ** next to a title explains that item in one or two lines. It opens by itself the first time you see a page.
- **📖** in the top bar opens the page of this manual for the screen you are on, at the section you are on.
- **Go to anything (Ctrl K)** finds any screen, section or record by name.

## How to read this manual {#how-to-read}

Every page of a screen has the same parts, so you always know where to look:

| Part | What it tells you | Level |
|---|---|---|
| At a glance | What the screen answers, who uses it, where it sits in the flow | Basic |
| Who sees what | Which roles and organisations see it, and what each may change | Basic |
| Structure | The sections, as they are on screen now (✓ described / not yet described) | Basic |
| Sections | Each section: what it shows, its controls and settings | Intermediate |
| Workflows | Numbered steps for each task, with the exact clicks | Basic → Intermediate |
| Settings and configuration | Every setting: meaning, default, who can change it | Intermediate |
| How it works | Architecture: modules, data, background jobs, calculations | Advanced |
| Troubleshooting | Symptom → cause → what to do | All |

Markers used in pages:

:::note
A **note** adds context.
:::

:::tip
A **tip** is a faster or better way.
:::

:::warn
**Careful** marks money, live trading, deletion or anything that cannot be undone.
:::

You only see the pages and the parts that belong to your role. A developer (platform team) sees everything; an
organisation's people see what belongs to their organisation; an individual sees their own accounts. See
[Roles and what each person sees](manual:roles).

## Your first day {#first-day}

:::steps
1. **Sign in** (top right). Set up two-factor sign-in when asked: [Access › My account](app:Access/me).
2. **Connect your notifications** (Telegram and e-mail) in [Access › My notifications](app:Access/notifications).
3. **See where things stand** on [Home](app:Overview): problems, feeds, order sending, approvals waiting.
4. **Read the page for your work:** traders start with [Signals](manual:page-signals) and [Signal cockpit](manual:page-cockpit);
   administrators with [Setup](manual:page-configuration) and [Access](manual:page-access); the platform team with
   [Operations runbook](manual:operations-runbook).
5. **Follow one trade end to end** in [One trade, end to end](manual:trading-flow).
:::

## Rules that never change {#rules}

- **Live trading is off by default.** Real orders need order sending switched on, approvals where required, and a person's decision.
- **Risk can always say no.** Every refusal names its reasons; nothing downstream can bypass it.
- **Decisions use market time** (closed bars), so the same data always gives the same decision.
- **Everything that changes something is audited** — who, what, when, why.
- **An order whose outcome is unknown is never sent again**; it is looked up at the broker or decided by a person.

## Where to go next {#next}

| You want to… | Read |
|---|---|
| Understand how COREI is built | [Architecture](manual:architecture) |
| Follow a trade from price to report | [One trade, end to end](manual:trading-flow) |
| Prove a formula and trade it | [From formula to live trade](manual:formula-to-live) |
| Know who sees and does what | [Roles and what each person sees](manual:roles) |
| Look up a screen, setting, permission or formula | Reference (left of this page) |
