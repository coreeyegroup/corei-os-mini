---
id: roles
title: Roles and what each person sees
group: Guides
audience: everyone
order: 12
code: [backend/src/corei_os_mini/access/catalogue.py, backend/src/corei_os_mini/access/routes.py, ui/src/audience.ts, backend/src/corei_os_mini/manual.py]
updated: 1.50.0
summary: Organisations, roles, permissions and scope — and how they decide what you see, in the screens and in this manual.
---
# Roles and what each person sees

> Three questions decide everything you see and do: **which organisation** you act for, **which roles** you hold there,
> and **which accounts** those roles cover.

```flow
title: How COREI decides what you may do
You|signed in -> Organisation|firm or individual -> Roles|what you may do -> Scope|which accounts -> Permission check|on every action, on the server
```

## Three kinds of people {#kinds}

| Who | Sees | Example |
|---|---|---|
| **Developer / platform team** | Everything: every organisation (with a logged reason), the server, the database, this whole manual | The team running this installation |
| **Firm** (an organisation with many people) | Their organisation only, within their roles: team, approvals, risk, trading | A trading firm: owner, traders, risk manager, quant |
| **Individual** (one person's organisation) | Their own accounts; family or delegates they share with | A private trader; a family viewer |

## Roles inside an organisation {#roles}

| Role | For | Can | Cannot (by default) |
|---|---|---|---|
| Owner | Firm or individual | Every permission inside the organisation | Anything outside it |
| Firm admin | Firm | People, roles, grants, settings, connections | — |
| Security officer | Firm | Two-factor policy, sessions, lock people, approve grants | — |
| Portfolio manager | Firm | Allocation, approve strategies for their books, rebalance | — |
| Trader | Firm | Orders, desks, manual signals | Edit limits |
| Quant / researcher | Firm | Strategies, backtests, research | Live runs |
| Risk manager | Firm | Limits, kill switches, approvals, live runs | — |
| Compliance | Firm | Rules, restricted lists, surveillance, reports; reads all trading | Trade |
| Operations / back office | Firm | Reconciliation, statements, corporate actions, fees | — |
| Auditor / viewer | Both | Read-only in scope; exports watermarked | Change anything |
| Family viewer | Individual | Sees the shared accounts only | Trade |
| Delegate trader | Individual | Trades the shared accounts within their limits | Beyond their limits |

**Classic roles** (from before organisations): Admin, Trading operations, Risk approver, Observer. They keep exactly the
reach they always had.

Each role is a set of **permissions** (for example `order.place`, `risk.limit.edit`, `strategy.version.approve`). An
organisation can adjust built-in roles and make its own in [Access › Roles](app:Access/roles). Every permission and the
API actions it opens are listed in [Reference · Permissions](manual:ref-permissions) (platform team).

## Scope and limits {#scope}

- A role can cover **all accounts** of the organisation or **named accounts** only.
  With named accounts only, the person sees and changes those accounts and nothing else of the organisation: lists, totals, searches, exports, Command and single records (since 1.48.0 this is applied in the database, not per screen).
- A role can **end on a date**.
- A person can have **limits**: order value, daily loss, live trading allowed or not, markets.
- **Separation of duties**: some pairs cannot be held together (for example, proposing and approving your own grant).

## Platform (developer) roles {#platform}

:::platform
| Role | For |
|---|---|
| Developer / platform owner | Every access and every control, in every organisation |
| Platform engineer | Releases, database, feeds, catalogue |
| Platform operations | Operates inside any organisation |
| Platform support | Reads any organisation to help its people |
| Platform security | Sessions, locks, incident mode, audit everywhere |
| Platform compliance | Regulatory reports across organisations and jurisdictions |

Entering an organisation always asks for a reason and is written to Access › Access log.
:::

## What you see in the screens {#screens}

- **Left bar and sections:** platform-only screens (System, Platform mode, Database…) appear only for the platform team.
  Advanced screens (Backfill, Collection plans, Instruments…) appear for firms and for people who switched on advanced
  screens; a link from a set-up step still opens them.
- **Buttons:** an action you may not take is hidden or disabled, and the server refuses it anyway.
  In Signal cockpit, the Decision queue and the order window the buttons ask the server in advance (1.48.0), so they match your exact permission. On other screens a button can still follow a broad role and the server then names the permission it needs.

## What you see in this manual {#manual}

The manual follows the same rules, **on the server**, before anything reaches your browser:

| A page or part marked | Is shown to |
|---|---|
| everyone | every signed-in person |
| platform | the developer / platform team |
| firm | people of a firm |
| individual | people of an individual organisation |
| a permission (e.g. `risk.limit.edit`) | people who hold it |

For example, *Signals* and *Signal cockpit* are for people who may see strategies (`strategy.view`); a family viewer or delegate trader does
not get them. Inside them, the steps for approving a plan appear only for people who may place orders.

A page you may not read answers exactly like a page that does not exist. Search never finds what you cannot read.

## Workflows {#workflows}

### Give someone a role {#give-role}
1. Open [Access › Team](app:Access/members) and click the person.
2. Under **Roles**, click **Add role**, choose the role, the scope (all or named accounts) and an end date if needed.
3. Save. If your organisation requires a second person to approve grants, it waits in [Access › Approvals](app:Access/approvals).
4. The person sees the new screens at their next page load.

### Check what a role can do {#check-role}
1. Open [Access › Roles](app:Access/roles).
2. Pick the role: every permission is listed with what it allows. **Compare** shows two roles side by side.

### Buttons that follow the server's own check (1.48.0, extended in 1.50.0) {#exact-buttons}
A control is shown when the server would accept the click for your login, not merely because of a broad role.

| Screens | Controls |
|---|---|
| Signal cockpit, Execution (Decision queue, Orders, order window) | Approve, reject, place, cancel, amend, release, resolve, look up, watch, run the research, promote a formula (1.48.0 and 1.50.0) |
| Risk | Set a trading state, playbooks, approve or reject a risk action, save and apply a profile, budgets, cases, reports, scenarios |
| Portfolio and Post-trade | Partitions, copy links, read the broker, reconcile, dispatch |
| Strategies and Strategy Studio › Case | Evaluate gates, move a case, waive a gate, record the candidate |
| Calculation graphs | Approve, retire, stop a binding |

About 96 controls on other screens (research tools, settings forms, Strategy Studio steps, option chain) still follow the broad roles Trading operations and Risk approver. They are planned with the role qualification of Part 7. Account scope and an action's own rules (four-eyes, limits) are always decided by the server at the click.
