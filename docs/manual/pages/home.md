---
id: page-overview
title: Home
group: Pages
view: Overview
audience: everyone
order: 1
code: [ui/src/App.tsx]
updated: 1.44.0
summary: Where things stand right now: problems, feeds, order sending, approvals, and how COREI works.
---
# Home

> Where things stand right now: problems, feeds, order sending, approvals, and how COREI works.

## At a glance {#glance}

Home is the first screen after sign-in. It answers **"is everything all right, and what needs me?"** in one look.

- **Left bar:** Home · open it: [Home](app:Overview)
- **📖** in the top bar opens this page at the section you are on.

## Who sees what {#who}

Everyone. What you see is limited to your organisation and roles.

## Structure {#structure}

The sections of this screen as they are on screen now (✓ described on this page, or not yet):

:::sections
:::

## Sections {#sections}

### Problems {#problems}
Anything that needs attention now: a feed down, a broker disconnected, a reconciliation break, an order in Unknown. Click one to open where it is fixed.

### Feeds {#feeds}
Each price source and how fresh its prices are.

### Order sending {#order-sending}
Whether real orders may be sent (paper always works). Switching it is in Setup › Order sending.

### Approvals waiting {#approvals}
Decisions waiting for you (grants, strategy versions, live orders with four-eyes).

### How COREI works {#how-corei-works}
The eight stages with live figures, and your path through them.

### Your path {#your-path}
The next set-up steps for your role, in order.

## Workflows {#workflows}

### Start your day {#start-day}
1. Open **Home** (first icon of the left bar).
2. Read **Problems** top to bottom; click each to fix it where it lives.
3. Check **Feeds** are fresh and **Order sending** is what you expect.
4. Open **Approvals waiting** if it shows a number.
5. Then go to your work screen (Command view, Signal cockpit, Execution…).

## Troubleshooting {#troubleshooting}

| Symptom | Cause | What to do |
|---|---|---|
| Home says "Sign in" | Your session ended (idle time-out or signed out) | Click **Sign in** top right |
| A problem does not go away | The cause is still there | Open it; the page it opens says what to do |

## Related {#related}

- [page-command](manual:page-command)
- [trading-flow](manual:trading-flow)
