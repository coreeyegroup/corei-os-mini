---
id: page-command
title: Command view
group: Pages
view: Command
audience: everyone
order: 2
code: [ui/src/CommandView.tsx, backend/src/corei_os_mini/command_api.py]
updated: 1.44.0
summary: Every account you may see — by person, broker, strategy, risk and execution — with what needs attention first.
---
# Command view

> Every account you may see — by person, broker, strategy, risk and execution — with what needs attention first.

## At a glance {#glance}

Command view answers **"across everything I run, what needs action first?"** It looks at every account you may see through five lenses.

```flow
Needs attention|first -> By person -> By broker -> By strategy -> By risk|80 % amber, 100 % red -> By execution|unknown first
```

- **Left bar:** Command · open it: [Command view](app:Command)
- **📖** in the top bar opens this page at the section you are on.

## Who sees what {#who}

People who look after several accounts: owners, risk managers, operations, the platform team. Each sees only accounts in their scope.

## Structure {#structure}

The sections of this screen as they are on screen now (✓ described on this page, or not yet):

:::sections
:::

## Sections {#sections}

### Needs attention {#attention}
What needs action first, across every account you may see

### By person {#person}
Each holder, their accounts and everything on them

### By broker {#broker}
Brokers, connections, logins, feeds and their accounts

### By strategy {#strategy}
Strategy runs and cockpit watches across accounts

### By risk {#risk}
Every limit used, per account: amber at 80 %, red at 100 %

### By execution {#execution}
One order blotter across accounts: unknown first

### Saved views {#views}
Your views and the ones shared with you

## Workflows {#workflows}

### Find what needs you first {#find-first}
1. Open **Command** › **Needs attention**.
2. Work from the top: each row says what is wrong and opens the place to fix it.

### Check one person's accounts {#one-person}
1. Open **By person** and find the holder.
2. Expand to see their accounts, strategies, positions, limits and orders.

### Save a view {#save-view}
1. Set filters in any lens.
2. Open **Saved views** and save it; you can share it with others in your organisation.

## Troubleshooting {#troubleshooting}

| Symptom | Cause | What to do |
|---|---|---|
| An account is missing | It is outside your scope | Ask your administrator to widen your role's scope |

## Related {#related}

- [page-risk](manual:page-risk)
- [page-execution](manual:page-execution)
