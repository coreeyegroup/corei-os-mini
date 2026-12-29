---
id: page-access
title: Access & organisations
group: Pages
view: Access
audience: everyone
order: 32
code: [ui/src/Access.tsx, ui/src/accessKit.tsx, backend/src/corei_os_mini/access_api.py, backend/src/corei_os_mini/access/, backend/src/corei_os_mini/notify.py]
updated: 1.44.0
summary: Who you are, which organisation you act for, and what each person may do — account, team, roles, approvals, settings.
---
# Access & organisations

> Who you are, which organisation you act for, and what each person may do — account, team, roles, approvals, settings.

## At a glance {#glance}

Access answers **"who is acting, for which organisation, with which permission?"**

```flow
My account|password, two-factor, devices -> Team|people, roles, limits -> Approvals|second person -> Settings|security, duties -> Activity|who changed what
```

- **Left bar:** Access · open it: [Access & organisations](app:Access)
- **📖** in the top bar opens this page at the section you are on.

## Who sees what {#who}

Everyone has **My account** and **My notifications**. Team, roles and settings need organisation permissions. The **Platform** group is for the developer team.

## Structure {#structure}

The sections of this screen as they are on screen now (✓ described on this page, or not yet):

:::sections
:::

## Sections {#sections}

### My account {#me}
Your profile, password, two-factor sign-in, devices, sign-in history, organisations and roles.

### My notifications {#notifications}
Connect your Telegram and e-mail; choose what reaches you, for which accounts, and quiet hours.

### Team {#members}
People in this organisation: roles, accounts, limits, invitations and groups. Open someone for their page.

### Roles {#roles}
What each role can and cannot do; adjust built-in roles; custom roles; compare roles.

### Approvals {#approvals}
Everything waiting for a decision, and the decisions taken.

### Family & delegates {#delegations}
Share named accounts with family, a delegate or an advisor: view, or view and trade.

**What a person limited to named accounts sees (1.48.0).** Only those accounts, everywhere: lists, totals, searches, exports, Command, and single records. The other accounts of the organisation do not exist for them; opening one of their records answers "not found", and a change for one is refused.

- **Limited:** a person whose active grants here all name accounts or account groups.
- **Not limited:** a platform role, a classic role in the first organisation, or any organisation-wide grant (owner, firm administrator, approver for the whole firm).
- **Taking a grant away** works at the person's next request.
- Risk limits still add up the whole organisation when such a person places an order: the order engine reads every book for its checks after it has confirmed the person's right to that one account.

### Access reviews {#reviews}
Roles due for confirmation, upcoming reviews, history and campaigns.

### Activity {#activity}
Who changed access, and every sign-in, in this organisation.

### Two-factor recovery {#recovery}
People who lost their authenticator and proved it with codes: approve or reject the reset.

### Settings {#settings}
Organisation details, security, approvals and duties, invitations, developer team access, history.

### Organisations {#platform-orgs}
Every organisation: create with its owner, open, edit, enter (logged), plan and limits, isolation, delete.

### Logins {#platform-users}
Every login: organisations, developer roles, lock, reset, delete.

### Invitations {#platform-invites}
Every invitation on the platform: pending, used, expired, revoked.

### Platform settings {#platform-settings}
Onboarding, legal links, developer access, ceilings, catalogue, reviews, plans, jurisdictions, history.

### Isolation tiers {#platform-tiers}
Each organisation's tier and every move to an own schema or a dedicated database.

### Notifications {#platform-notify}
The COREI Telegram bot, the e-mail service, test sends and every delivery across organisations.

### Sign-in security {#platform-signin}
Two-factor for everyone, developer logins, step-up and recovery codes, sign-in monitor, recovery requests, emergency.

### Access log {#platform-log}
Every developer-team entry into an organisation, with its reason.

### Permission map {#permissions}
Developer tool: every API action, the permission it needs and whether you can do it here.

## Workflows {#workflows}

### Set up two-factor sign-in {#mfa}
1. Open **My account**, click **Set up two-factor**.
2. Scan the QR code with an authenticator app; type the 6-digit code.
3. Save the **recovery codes** somewhere safe (they are shown once).

### Connect Telegram and e-mail {#notify}
1. Open **My notifications**, click **Connect Telegram**; open the link; press **Start** in Telegram.
2. Choose what reaches you, for which accounts, and quiet hours.

### Invite a person {#invite}
1. Open **Team**, click **Add person** and choose **Invite** (they choose their own login); enter e-mail, role and scope.
2. They accept the link and sign up; their grant may wait for approval.

See also [Roles and what each person sees](manual:roles).

## How it works {#how}

- Every organisation's records are separated by row-level security; each API action needs one permission.
- Named-account grants are applied in the database as a second, narrowing row rule beside the organisation rule, on every table that carries an account. A screen cannot forget it.
- Buttons in Signal cockpit, Execution and Orders ask the server in advance whether it would accept the click (`POST /api/access/may`), so they follow your permission in this organisation. Elsewhere a button may still be shown to a role the server then refuses; the refusal names the permission.
- Sign-in: password, two-factor (required by the platform floor), step-up for sensitive actions, recovery codes.
:::platform
Code: `access/` (catalogue, routes, service, security, tiers), `access_api.py`, `operator_auth.py`, `notify.py`,
`authcodes.py`. Every route's permission: [Reference · Permissions](manual:ref-permissions).
:::

## Troubleshooting {#troubleshooting}

| Symptom | Cause | What to do |
|---|---|---|
| Access shows "You are signed out" | Your session ended | Click **Sign in** |
| Lost authenticator | The phone is lost or reset | Use a recovery code, or ask your owner for a reset |

## Related {#related}

- [roles](manual:roles)
- [page-configuration](manual:page-configuration)
