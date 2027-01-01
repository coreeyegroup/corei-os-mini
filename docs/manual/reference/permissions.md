---
id: ref-permissions
title: Reference · Permissions and API routes
group: Reference
audience: platform
order: 2
generated: true
---
# Reference · Permissions and API routes

> Written by `scripts/docs_generate.py` from the code on every release. Do not edit by hand: change the code and run the script.

Every permission a role can hold, then every API route with the permission it needs. `AUTH` means "signed in"; the handler then checks the person itself. Classic roles: the four original roles that can still reach the route.

## Permissions

| Permission | Meaning |
|---|---|
| `account.connect` | Connect brokers, FX servers and exchanges |
| `account.credentials.rotate` | Replace or revoke API keys (never display them) |
| `account.edit` | Edit accounts and connections |
| `account.view` | See accounts, balances and positions |
| `audit.export` | Export the audit trail (watermarked) |
| `audit.view` | Read the audit trail |
| `compliance.reports` | Produce regulatory reports |
| `compliance.rules.edit` | Edit compliance rules and restricted lists |
| `compliance.surveillance` | Review surveillance alerts |
| `compliance.view` | See compliance |
| `data.import` | Import data |
| `data.view` | See market data |
| `integration.keys.manage` | Manage automation API keys |
| `ops.corporate.actions` | Process corporate actions |
| `ops.fees` | Maintain fee schedules |
| `ops.reconcile` | Reconcile with brokers |
| `ops.statements` | Produce statements |
| `org.admin` | Administer the organisation (umbrella: Admin) |
| `org.consents.decide` | Approve or refuse platform access requests |
| `org.delegations.manage` | Grant family, delegate or advisor access to accounts |
| `org.export` | Export the organisation's records |
| `org.grants.approve` | Approve role grants |
| `org.grants.propose` | Propose role grants |
| `org.members.manage` | Add, suspend and remove members |
| `org.notices.read` | Read organisation notices (platform access, roll proposals) |
| `org.reviews.decide` | Confirm or remove grants in access reviews |
| `org.roles.manage` | Create and edit custom roles |
| `org.settings.edit` | Change organisation settings |
| `org.sod.manage` | Edit separation-of-duty rules |
| `org.view` | See the organisation (umbrella: Observer) |
| `platform.access.log` | Read the platform access log |
| `platform.catalogue.edit` | Edit instruments, providers, templates |
| `platform.compliance.reports` | Cross-organisation regulatory reports |
| `platform.database` | Database administration |
| `platform.enter.any` | Enter any organisation |
| `platform.feeds.manage` | Manage market-data feeds and bridges |
| `platform.jurisdictions.edit` | Edit jurisdiction rule profiles |
| `platform.kill.system` | System-wide kill switch |
| `platform.release` | Releases and updates |
| `platform.security.incident` | Incident mode, lock organisations and users |
| `platform.settings.edit` | Change platform settings, ceilings and onboarding |
| `platform.tenants.manage` | Create, suspend and configure organisations |
| `platform.users.manage` | Manage every user and platform role |
| `portfolio.allocate` | Set allocations and targets |
| `portfolio.rebalance` | Rebalance books |
| `portfolio.view` | See the portfolio and P&L |
| `risk.approve` | Approve as risk (umbrella: Risk approver) |
| `risk.case.manage` | Open and work risk cases, reports and monitors |
| `risk.kill.switch` | Use kill switches |
| `risk.limit.edit` | Create and tighten limits |
| `risk.limit.loosen` | Loosen limits (second person) |
| `risk.live.approve` | Approve live trading |
| `risk.view` | See risk |
| `security.mfa.policy` | Set the two-factor and session policy |
| `security.sessions.manage` | End members' sessions |
| `security.users.lock` | Lock and unlock members |
| `strategy.backtest` | Run backtests and research |
| `strategy.edit` | Create and edit strategies |
| `strategy.run.activate` | Activate runs |
| `strategy.run.propose` | Propose runs |
| `strategy.version.approve` | Approve strategy versions |
| `strategy.view` | See strategies and results |
| `trading.desk.run` | Start and stop desks and runs |
| `trading.live` | Trade real money (live accounts) |
| `trading.operate` | Operate trading (umbrella: Trading operations) |
| `trading.order.cancel` | Cancel orders |
| `trading.order.place` | Place and amend orders |
| `trading.signal.manual` | Send manual signals |
| `trading.view` | See orders, fills, desks and runs |

## API routes

| Method | Route | Permission | Classic roles |
|---|---|---|---|
| GET | `/api/access/activity` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/approvals` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/approvals/approve-all` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/approvals/more` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/catalogue` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/consents/{consent_id}/decision` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/decide` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/delegations` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/delegations` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/access/delegations/{grant_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/endpoints` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/grants` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/grants/{grant_id}/decision` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/grants/{grant_id}/end` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/groups` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/groups` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| DELETE | `/api/access/groups/{group_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/access/groups/{group_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/groups/{group_id}/grant` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/invites` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/invites` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/invites/{invite_id}/resend` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/invites/{invite_id}/revoke` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/may` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/me` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/me/drop-classic-roles` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/me/history` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/me/profile` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/access/me/profile` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/me/sessions` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| DELETE | `/api/access/me/sessions/{session_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/me/shared` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/me/shared/{grant_id}/decline` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/members` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/members` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/members/{membership_id}/status` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/notices` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/organisation/close` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/organisation/history` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/access/organisation/profile` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/overview` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/password-requests/{request_id}/dismiss` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/people-find` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/people/import` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/people/{membership_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/access/people/{membership_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/people/{membership_id}/end-sessions` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/access/people/{membership_id}/limits` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/people/{membership_id}/lock` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/people/{membership_id}/make-owner` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/people/{membership_id}/remove` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/people/{membership_id}/rename` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/people/{membership_id}/require-two-factor` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/people/{membership_id}/reset-password` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/people/{membership_id}/reset-two-factor` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/platform/access-log` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/platform/consents` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/platform/invites` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/platform/invites/{invite_id}/resend` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/platform/invites/{invite_id}/revoke` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| DELETE | `/api/access/platform/jurisdictions/{code}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/access/platform/jurisdictions/{code}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/platform/organisations` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/platform/settings` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/platform/settings/history` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/access/platform/settings/{key}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/platform/tenants` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/platform/tenants` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/platform/tenants-tiers` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/platform/tenants/{tenant_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/access/platform/tenants/{tenant_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/platform/tenants/{tenant_id}/delete` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/platform/tenants/{tenant_id}/invites` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/platform/tenants/{tenant_id}/owner-invite` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/platform/tenants/{tenant_id}/owner-invite-email` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/platform/tenants/{tenant_id}/people` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/platform/tenants/{tenant_id}/people/{membership_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/platform/tenants/{tenant_id}/people/{membership_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/platform/tenants/{tenant_id}/tier` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/platform/tenants/{tenant_id}/tier/rollback` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/platform/tier-moves` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/platform/users` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/platform/users` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/access/platform/users/{user_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/platform/users/{user_id}/action` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/access/platform/users/{user_id}/platform-roles` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/platform/users/{user_id}/rename` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| DELETE | `/api/access/review-campaign` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/review-campaign` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/reviews` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/reviews/page` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/reviews/{grant_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/roles` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| DELETE | `/api/access/roles/{code}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/access/roles/{code}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/self-approvals/{item_id}/review` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/settings` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/access/settings` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/signup` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/signup/invite` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/signup/legal` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/signup/options` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/sod` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/sod` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| DELETE | `/api/access/sod/{rule_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/access/switch` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/access/whoami-address` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/admin/db/tables` | `org.admin\|platform.database` | ADMIN |
| POST | `/api/admin/db/tables` | `org.admin\|platform.database` | ADMIN |
| POST | `/api/admin/db/tables/{table}/columns` | `org.admin\|platform.database` | ADMIN |
| PATCH | `/api/admin/db/tables/{table}/columns/{column}` | `org.admin\|platform.database` | ADMIN |
| POST | `/api/admin/db/tables/{table}/columns/{column}/drop` | `org.admin\|platform.database` | ADMIN |
| POST | `/api/admin/db/tables/{table}/drop` | `org.admin\|platform.database` | ADMIN |
| GET | `/api/admin/db/tables/{table}/rows` | `org.admin\|platform.database` | ADMIN |
| PATCH | `/api/admin/db/tables/{table}/rows` | `org.admin\|platform.database` | ADMIN |
| POST | `/api/admin/db/tables/{table}/rows` | `org.admin\|platform.database` | ADMIN |
| POST | `/api/admin/db/tables/{table}/rows/delete` | `org.admin\|platform.database` | ADMIN |
| POST | `/api/admin/db/tables/{table}/rows/linked` | `org.admin\|platform.database` | ADMIN |
| GET | `/api/admin/user-account-options` | `org.members.manage\|platform.users.manage` | ADMIN |
| GET | `/api/admin/users` | `org.members.manage\|platform.users.manage` | ADMIN |
| POST | `/api/admin/users` | `org.members.manage\|platform.users.manage` | ADMIN |
| PUT | `/api/admin/users/{user_id}` | `org.members.manage\|platform.users.manage` | ADMIN |
| POST | `/api/admin/users/{user_id}/mfa-reset` | `org.members.manage\|platform.users.manage` | ADMIN |
| POST | `/api/admin/users/{user_id}/password` | `org.members.manage\|platform.users.manage` | ADMIN |
| GET | `/api/bridge-enroll/files/{name}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/bridge-enroll/{code}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/bridge-enroll/{code}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/calc/bindings` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/calc/bindings` | `strategy.version.approve` | RISK_APPROVER |
| DELETE | `/api/calc/bindings/{binding_id}` | `strategy.version.approve` | RISK_APPROVER |
| GET | `/api/calc/flow` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/calc/flow/live` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/calc/formulas` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/calc/formulas/{fid}/evaluate` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/calc/graphs` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/calc/graphs` | `strategy.edit` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/calc/graphs/{code}` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/calc/graphs/{code}/draft` | `strategy.edit` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/calc/graphs/{code}/usage` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/calc/graphs/{code}/versions/{n}` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/calc/graphs/{code}/versions/{n}/{action}` | `strategy.edit\|strategy.version.approve` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/calc/graphs/{src}/copy` | `strategy.edit` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/calc/nodes` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/calc/parity` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/calc/preview` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/calc/runs` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/calc/validate` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/cockpit/decisions` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/cockpit/decisions/{decision_id}/approve` | `trading.order.place` | TRADING_OPS |
| GET | `/api/cockpit/decisions/{decision_id}/history` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/cockpit/decisions/{decision_id}/reject` | `trading.order.place` | TRADING_OPS |
| GET | `/api/cockpit/formula` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/cockpit/grades` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/cockpit/history` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/cockpit/protection` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/cockpit/protection/{step_id}/resolve` | `trading.order.place` | TRADING_OPS |
| GET | `/api/cockpit/settings` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/cockpit/settings` | `org.settings.edit` | ADMIN |
| GET | `/api/cockpit/targets` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/cockpit/tick` | `strategy.run.activate` | TRADING_OPS |
| GET | `/api/cockpit/truth/cells` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/cockpit/truth/cells/{cell_id}` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/cockpit/truth/cells/{cell_id}/library` | `strategy.edit` | RISK_APPROVER |
| POST | `/api/cockpit/truth/cells/{cell_id}/status` | `strategy.backtest` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/cockpit/truth/run` | `strategy.backtest` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/cockpit/truth/runs` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/cockpit/truth/status` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/cockpit/view` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/cockpit/watches` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/cockpit/watches` | `strategy.run.activate` | TRADING_OPS |
| DELETE | `/api/cockpit/watches/{watch_id}` | `strategy.run.activate` | TRADING_OPS |
| PUT | `/api/cockpit/watches/{watch_id}` | `strategy.run.activate` | TRADING_OPS |
| POST | `/api/cockpit/watches/{watch_id}/evaluate` | `strategy.run.activate` | TRADING_OPS |
| GET | `/api/command` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/command/accounts/{account_id}` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/command/attention` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/command/views` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/command/views` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| DELETE | `/api/command/views/{view_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/command/views/{view_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/config/accounts/import` | `account.edit` | TRADING_OPS |
| POST | `/api/config/accounts/{account_id}/broker-login/start` | `account.credentials.rotate` | TRADING_OPS |
| POST | `/api/config/accounts/{account_id}/broker-login/totp` | `account.credentials.rotate` | TRADING_OPS |
| GET | `/api/config/accounts/{account_id}/broker-reads` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/config/accounts/{account_id}/mt5-addresses/refresh` | `account.connect` | TRADING_OPS |
| POST | `/api/config/accounts/{account_id}/mt5-latency` | `account.connect` | TRADING_OPS |
| POST | `/api/config/accounts/{account_id}/mt5-server` | `account.edit` | TRADING_OPS |
| POST | `/api/config/accounts/{account_id}/order-check` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/config/accounts/{account_id}/read-from-broker` | `account.connect` | TRADING_OPS |
| GET | `/api/config/accounts/{account_id}/routes` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/config/accounts/{account_id}/routes` | `account.edit` | TRADING_OPS |
| DELETE | `/api/config/accounts/{account_id}/routes/{route_id}` | `account.edit` | TRADING_OPS |
| PUT | `/api/config/accounts/{account_id}/routes/{route_id}` | `account.edit` | TRADING_OPS |
| POST | `/api/config/accounts/{account_id}/routes/{route_id}/new-token` | `account.credentials.rotate` | TRADING_OPS |
| PUT | `/api/config/accounts/{account_id}/routes/{route_id}/token` | `account.credentials.rotate` | TRADING_OPS |
| GET | `/api/config/accounts/{account_id}/symbol-specs` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/config/accounts/{account_id}/symbol-specs` | `account.edit` | TRADING_OPS |
| GET | `/api/config/adapters` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/config/alerts/channels` | `org.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/config/alerts/channels` | `org.settings.edit` | TRADING_OPS |
| DELETE | `/api/config/alerts/channels/{channel_id}` | `org.settings.edit` | TRADING_OPS |
| PUT | `/api/config/alerts/channels/{channel_id}` | `org.settings.edit` | TRADING_OPS |
| POST | `/api/config/alerts/channels/{channel_id}/test` | `org.settings.edit` | TRADING_OPS |
| GET | `/api/config/alerts/outbox` | `org.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/config/algorithms` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/config/approvals` | `org.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/config/approvals/{request_id}/decision` | `risk.approve` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/config/approvals/{request_id}/withdraw` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/config/audit` | `audit.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/config/bridge-nodes` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/config/bridge-nodes` | `account.connect` | TRADING_OPS |
| GET | `/api/config/bridge-nodes/tunnel` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/config/bridge-nodes/tunnel` | `account.connect` | ADMIN |
| POST | `/api/config/bridge-nodes/tunnel/test` | `account.connect` | TRADING_OPS |
| DELETE | `/api/config/bridge-nodes/{node_id}` | `account.connect` | TRADING_OPS |
| GET | `/api/config/bridge-nodes/{node_id}` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/config/bridge-nodes/{node_id}` | `account.connect` | TRADING_OPS |
| POST | `/api/config/bridge-nodes/{node_id}/attach` | `account.connect` | TRADING_OPS |
| POST | `/api/config/bridge-nodes/{node_id}/check` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/config/bridge-nodes/{node_id}/code` | `account.connect` | TRADING_OPS |
| POST | `/api/config/bridge-nodes/{node_id}/detach` | `account.connect` | TRADING_OPS |
| GET | `/api/config/bridge-nodes/{node_id}/tunnel-keys` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/config/connections/{connection_id}/api-check` | `account.connect` | TRADING_OPS |
| GET | `/api/config/connections/{connection_id}/latency` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/config/deployments` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/config/deployments` | `strategy.run.propose` | TRADING_OPS |
| DELETE | `/api/config/deployments/{deployment_id}` | `strategy.run.propose` | TRADING_OPS |
| PUT | `/api/config/deployments/{deployment_id}` | `strategy.run.propose` | TRADING_OPS |
| POST | `/api/config/deployments/{deployment_id}/{action}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/config/execution-controls` | `org.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/config/execution-controls/{environment}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/config/export/{entity}.csv` | `audit.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/config/health` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/config/instruments/{instrument_id}/broker-hours` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/config/integrations` | `org.view` | ADMIN, RISK_APPROVER, TRADING_OPS |
| POST | `/api/config/integrations` | `integration.keys.manage` | ADMIN |
| GET | `/api/config/integrations/ask` | `org.view` | ADMIN, RISK_APPROVER, TRADING_OPS |
| POST | `/api/config/integrations/ask` | `data.view` | ADMIN, RISK_APPROVER, TRADING_OPS |
| GET | `/api/config/integrations/catalog` | `org.view` | ADMIN, RISK_APPROVER, TRADING_OPS |
| POST | `/api/config/integrations/keys/{key_id}/revoke` | `integration.keys.manage` | ADMIN |
| DELETE | `/api/config/integrations/webhooks/{webhook_id}` | `integration.keys.manage` | ADMIN |
| POST | `/api/config/integrations/webhooks/{webhook_id}/test` | `integration.keys.manage` | ADMIN |
| DELETE | `/api/config/integrations/{client_id}` | `integration.keys.manage` | ADMIN |
| PUT | `/api/config/integrations/{client_id}` | `integration.keys.manage` | ADMIN |
| POST | `/api/config/integrations/{client_id}/keys` | `integration.keys.manage` | ADMIN |
| POST | `/api/config/integrations/{client_id}/keys/rotate` | `integration.keys.manage` | ADMIN |
| GET | `/api/config/integrations/{client_id}/signals` | `org.view` | ADMIN, RISK_APPROVER, TRADING_OPS |
| GET | `/api/config/integrations/{client_id}/usage` | `org.view` | ADMIN, RISK_APPROVER, TRADING_OPS |
| GET | `/api/config/integrations/{client_id}/webhooks` | `org.view` | ADMIN, RISK_APPROVER, TRADING_OPS |
| POST | `/api/config/integrations/{client_id}/webhooks` | `integration.keys.manage` | ADMIN |
| GET | `/api/config/live-readiness` | `org.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/config/live-readiness/exceptions` | `risk.live.approve` | RISK_APPROVER |
| POST | `/api/config/live-readiness/exceptions/{exception_id}/revoke` | `risk.live.approve` | RISK_APPROVER |
| POST | `/api/config/mt5/account-setup` | `account.connect` | TRADING_OPS |
| POST | `/api/config/mt5/broker-search` | `account.connect` | TRADING_OPS |
| POST | `/api/config/mt5/latency` | `account.connect` | TRADING_OPS |
| POST | `/api/config/mt5/server-file` | `account.connect` | TRADING_OPS |
| GET | `/api/config/mt5/server-file/{catalog_id}/access-points` | `account.view` | TRADING_OPS |
| GET | `/api/config/mt5/server-file/{catalog_id}/server` | `account.view` | TRADING_OPS |
| GET | `/api/config/mt5/server-file/{catalog_id}/servers` | `account.view` | TRADING_OPS |
| GET | `/api/config/network` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/config/overview` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/config/platform-mode` | `org.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/config/platform-mode` | `org.settings.edit` | ADMIN |
| PUT | `/api/config/platform-mode/operating` | `org.settings.edit` | ADMIN |
| POST | `/api/config/platform-mode/reset-test-data` | `org.settings.edit` | ADMIN |
| GET | `/api/config/policies` | `org.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/config/policies/{key}` | `org.settings.edit` | RISK_APPROVER |
| GET | `/api/config/strategies` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/config/strategies` | `strategy.edit` | TRADING_OPS |
| DELETE | `/api/config/strategies/{strategy_id}` | `org.admin` | ADMIN |
| PUT | `/api/config/strategies/{strategy_id}` | `strategy.edit` | TRADING_OPS |
| POST | `/api/config/strategies/{strategy_id}/archive` | `strategy.edit` | TRADING_OPS |
| GET | `/api/config/strategies/{strategy_id}/lifecycle` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/config/strategies/{strategy_id}/restore` | `strategy.edit` | TRADING_OPS |
| GET | `/api/config/strategies/{strategy_id}/versions` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/config/strategies/{strategy_id}/versions` | `strategy.edit` | TRADING_OPS |
| GET | `/api/config/strategy-tombstones` | `org.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| DELETE | `/api/config/strategy-versions/{version_id}` | `strategy.edit` | TRADING_OPS |
| PUT | `/api/config/strategy-versions/{version_id}` | `strategy.edit` | TRADING_OPS |
| POST | `/api/config/strategy-versions/{version_id}/approve` | `strategy.version.approve` | RISK_APPROVER |
| POST | `/api/config/strategy-versions/{version_id}/retire` | `strategy.version.approve` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/config/summary` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/config/tree` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/config/update` | `org.admin\|platform.release` | ADMIN |
| POST | `/api/config/update/apply` | `org.admin\|platform.release` | ADMIN |
| POST | `/api/config/update/check` | `org.admin\|platform.release` | ADMIN |
| POST | `/api/config/upstox/account-setup` | `account.connect` | TRADING_OPS |
| POST | `/api/config/venues` | `account.connect` | TRADING_OPS |
| GET | `/api/config/{entity}` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/config/{entity}` | `account.edit` | TRADING_OPS |
| DELETE | `/api/config/{entity}/{record_id}` | `account.edit` | TRADING_OPS |
| GET | `/api/config/{entity}/{record_id}` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/config/{entity}/{record_id}` | `account.edit` | TRADING_OPS |
| POST | `/api/config/{entity}/{record_id}/archive` | `account.edit` | TRADING_OPS |
| POST | `/api/config/{entity}/{record_id}/delete-permanently` | `account.edit` | TRADING_OPS |
| DELETE | `/api/config/{owner}/{owner_id}/credential` | `account.credentials.rotate` | TRADING_OPS |
| PUT | `/api/config/{owner}/{owner_id}/credential` | `account.credentials.rotate` | TRADING_OPS |
| GET | `/api/config/{owner}/{owner_id}/credential-use` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/demo/market-data/assess` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/demo/paper-runs` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/governance/evidence` | `compliance.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/governance/evidence` | `compliance.reports` | ADMIN, RISK_APPROVER |
| GET | `/api/governance/evidence/summary` | `compliance.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/governance/evidence/{evidence_id}/withdraw` | `compliance.reports` | ADMIN, RISK_APPROVER |
| GET | `/api/infra/database` | `org.admin\|platform.release\|platform.feeds.manage` | ADMIN |
| POST | `/api/infra/database/sessions/{pid}/cancel` | `org.admin\|platform.release\|platform.feeds.manage` | ADMIN |
| GET | `/api/infra/edits` | `org.admin\|platform.release\|platform.feeds.manage` | ADMIN |
| GET | `/api/infra/health` | `org.admin\|platform.release\|platform.feeds.manage` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/infra/history/files` | `org.admin\|platform.release\|platform.feeds.manage` | ADMIN |
| POST | `/api/infra/history/query` | `org.admin\|platform.release\|platform.feeds.manage` | ADMIN |
| POST | `/api/infra/query` | `org.admin\|platform.release\|platform.feeds.manage` | ADMIN |
| GET | `/api/infra/tables/{table}` | `org.admin\|platform.release\|platform.feeds.manage` | ADMIN |
| PATCH | `/api/infra/tables/{table}/rows` | `org.admin\|platform.release\|platform.feeds.manage` | ADMIN |
| POST | `/api/infra/tables/{table}/rows` | `org.admin\|platform.release\|platform.feeds.manage` | ADMIN |
| POST | `/api/infra/tables/{table}/rows/delete` | `org.admin\|platform.release\|platform.feeds.manage` | ADMIN |
| GET | `/api/intel/correlation` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/intel/events` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/intel/events` | `data.import` | TRADING_OPS |
| POST | `/api/intel/events/import` | `data.import` | TRADING_OPS |
| POST | `/api/intel/events/import-holidays` | `data.import` | TRADING_OPS |
| DELETE | `/api/intel/events/{eid}` | `data.import` | TRADING_OPS |
| GET | `/api/intel/fires` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/intel/history` | `data.import` | TRADING_OPS |
| GET | `/api/intel/indicators` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/intel/indicators` | `data.import` | TRADING_OPS |
| DELETE | `/api/intel/indicators/{iid}` | `data.import` | TRADING_OPS |
| PUT | `/api/intel/indicators/{iid}` | `data.import` | TRADING_OPS |
| GET | `/api/intel/instrument/{account_id}/{broker_symbol}` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/intel/instruments` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/intel/overview` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/intel/refresh` | `data.import` | TRADING_OPS |
| GET | `/api/intel/rules` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/intel/rules` | `data.import` | TRADING_OPS |
| POST | `/api/intel/rules/preview` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| DELETE | `/api/intel/rules/{rid}` | `data.import` | TRADING_OPS |
| PUT | `/api/intel/rules/{rid}` | `data.import` | TRADING_OPS |
| GET | `/api/intel/screener` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/intel/sessions` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/intel/settings` | `data.import` | TRADING_OPS |
| GET | `/api/intel/sources/{instrument_id}` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/intel/status` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/intel/strength` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/intel/watchlists` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/intel/watchlists` | `data.import` | TRADING_OPS |
| DELETE | `/api/intel/watchlists/{wid}` | `data.import` | TRADING_OPS |
| PUT | `/api/intel/watchlists/{wid}` | `data.import` | TRADING_OPS |
| GET | `/api/manual` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/manual/feedback` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/manual/feedback/{feedback_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/manual/health` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/manual/page/{page_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/manual/search` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/market-data/assessments/{assessment_id}` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/md/backups` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/md/backups/run` | `data.import\|platform.feeds.manage` | TRADING_OPS |
| GET | `/api/md/bars/{account_id}/{broker_symbol}` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/md/bridge/files/{name}` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/md/catalog/{account_id}` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/md/catalog/{account_id}/collect` | `data.import\|platform.feeds.manage` | TRADING_OPS |
| POST | `/api/md/catalog/{account_id}/instrument` | `data.import\|platform.feeds.manage` | TRADING_OPS |
| GET | `/api/md/catalog/{account_id}/popular` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/md/catalog/{account_id}/refresh` | `data.import\|platform.feeds.manage` | TRADING_OPS |
| GET | `/api/md/collectors` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/md/controls` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/md/controls/{scope}` | `data.import\|platform.feeds.manage` | TRADING_OPS |
| POST | `/api/md/estimate` | `data.import\|platform.feeds.manage` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/md/events` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/md/files` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/md/gaps` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/md/imports` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/md/imports` | `data.import\|platform.feeds.manage` | TRADING_OPS |
| GET | `/api/md/instruments` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/md/jobs` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/md/jobs` | `data.import\|platform.feeds.manage` | TRADING_OPS |
| POST | `/api/md/jobs/{job_id}/cancel` | `data.import\|platform.feeds.manage` | TRADING_OPS |
| GET | `/api/md/latest` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/md/leases` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/md/markets` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/md/plans` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/md/plans` | `data.import\|platform.feeds.manage` | TRADING_OPS |
| GET | `/api/md/plans/disk-paused` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/md/plans/disk-paused/resume` | `data.import\|platform.feeds.manage` | TRADING_OPS |
| PUT | `/api/md/plans/{plan_id}` | `data.import\|platform.feeds.manage` | TRADING_OPS |
| POST | `/api/md/plans/{plan_id}/status` | `data.import\|platform.feeds.manage` | TRADING_OPS |
| POST | `/api/md/push` | `data.import\|platform.feeds.manage` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/md/push-token/{connection_id}` | `data.import\|platform.feeds.manage` | TRADING_OPS |
| GET | `/api/md/push/ea` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/md/push/terminals` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/md/quality` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/md/quality/{account_id}/{broker_symbol}` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/md/sources` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/md/ticks/{account_id}/{broker_symbol}` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/notifications/inbox` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/notifications/inbox/read` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/notifications/me` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| DELETE | `/api/notifications/me/contacts/{contact_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/notifications/me/email` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/notifications/me/email/verify` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/notifications/me/prefs` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/notifications/me/telegram/link` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/notifications/me/test` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/notifications/platform/end-sessions` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/notifications/platform/log` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/notifications/platform/providers` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/notifications/platform/providers/{kind}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/notifications/platform/signin` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/notifications/platform/signin` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/notifications/platform/test` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/notifications/recovery` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/notifications/recovery/{request_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/oauth/upstox/callback` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/oc/basket` | `trading.order.place` | TRADING_OPS |
| POST | `/api/oc/basket/preview` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/oc/baskets` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/oc/baskets/{basket_id}/close` | `trading.order.place` | TRADING_OPS |
| POST | `/api/oc/baskets/{basket_id}/exit-plan` | `trading.order.place` | TRADING_OPS |
| POST | `/api/oc/baskets/{basket_id}/unwind` | `trading.order.place` | TRADING_OPS |
| GET | `/api/oc/book` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/oc/broker` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/oc/calendar` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/oc/chain` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/oc/contracts/sync` | `data.import` | TRADING_OPS |
| GET | `/api/oc/coverage` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/oc/events` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/oc/events` | `data.import` | TRADING_OPS |
| POST | `/api/oc/events/import` | `data.import` | TRADING_OPS |
| DELETE | `/api/oc/events/{event_id}` | `data.import` | TRADING_OPS |
| POST | `/api/oc/exit-all` | `trading.order.place` | TRADING_OPS |
| GET | `/api/oc/expiries` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/oc/history` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/oc/history/import` | `data.import` | TRADING_OPS |
| POST | `/api/oc/intel` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/oc/intel/models` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/oc/intel/report` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/oc/intraday` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/oc/journal` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/oc/levels` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/oc/order-check` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/oc/participants` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/oc/participants` | `data.import` | TRADING_OPS |
| POST | `/api/oc/payoff` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/oc/plan` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/oc/plans` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/oc/positions` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/oc/prep/run` | `data.import` | TRADING_OPS |
| GET | `/api/oc/providers` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/oc/rules` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/oc/rules` | `data.import` | RISK_APPROVER |
| POST | `/api/oc/select` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/oc/selector/backtest` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/oc/selector/report` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/oc/session` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/oc/sources` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/oc/term` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/oc/underlyings` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/oc/watches` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/oc/watches` | `data.import` | TRADING_OPS |
| DELETE | `/api/oc/watches/{watch_id}` | `data.import` | TRADING_OPS |
| PUT | `/api/oc/watches/{watch_id}` | `data.import` | TRADING_OPS |
| POST | `/api/oc/watches/{watch_id}/run` | `data.import` | TRADING_OPS |
| POST | `/api/operator/login` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/operator/logout` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/operator/mfa/confirm` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/operator/mfa/disable` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/operator/mfa/recovery-codes` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/operator/mfa/start` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/operator/mfa/status` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/operator/password` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/operator/password/forgot` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/operator/password/reset` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/operator/prefs` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/operator/prefs/{key}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/operator/reauth` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/operator/reauth/code` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/operator/recovery/start` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/operator/recovery/submit` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/operator/session` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/paper-runs/{run_id}` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/research/v1/bars` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/research/v1/capabilities` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/strategy-intel/cases` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/strategy-intel/cases/{strategy_id}` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/strategy-intel/cases/{strategy_id}` | `strategy.edit` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/strategy-intel/cases/{strategy_id}/assistant` | `strategy.edit` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/strategy-intel/cases/{strategy_id}/candidate` | `strategy.edit` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/strategy-intel/cases/{strategy_id}/gates` | `risk.approve` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/strategy-intel/cases/{strategy_id}/gates/{gate}` | `risk.approve` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/strategy-intel/cases/{strategy_id}/history` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/strategy-intel/cases/{strategy_id}/move` | `strategy.edit` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/strategy-intel/cases/{strategy_id}/waive` | `risk.approve` | RISK_APPROVER |
| GET | `/api/strategy-intel/challengers` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/strategy-intel/challengers` | `strategy.run.propose` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/strategy-intel/challengers/{challenger_id}/end` | `strategy.run.propose` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/strategy-intel/challengers/{challenger_id}/evaluate` | `strategy.run.propose` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/strategy-intel/context/{deployment_id}` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/strategy-intel/live` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/strategy-intel/monitor` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/strategy-intel/monitor/run` | `strategy.backtest` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/strategy-intel/options/catalogue` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/strategy-intel/options/preview` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/strategy-intel/portfolio` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/strategy-intel/portfolio/proposals` | `strategy.edit` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/strategy-intel/portfolio/proposals/{proposal_id}/decide` | `portfolio.allocate` | RISK_APPROVER |
| GET | `/api/strategy-intel/readiness` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/strategy-intel/readiness/{strategy_id}` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/strategy-intel/research/capacity/{strategy_id}` | `strategy.backtest` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/strategy-intel/research/leaderboard` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/strategy-intel/research/log` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/strategy-intel/research/regime/{backtest_id}` | `strategy.backtest` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/strategy-intel/research/robustness/{backtest_id}` | `strategy.backtest` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/strategy-intel/runs-line` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/strategy-intel/settings` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/strategy-intel/settings` | `org.settings.edit` | RISK_APPROVER |
| GET | `/api/strategy-intel/traces/{deployment_id}` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/studio/contract` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/studio/deployments/{deployment_id}/pipeline` | `strategy.run.activate` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/studio/deployments/{deployment_id}/roll` | `strategy.run.activate` | RISK_APPROVER |
| POST | `/api/studio/describe` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/studio/groups` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/studio/guided` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/studio/overrides` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/studio/overrides` | `strategy.run.activate` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/studio/overrides/{override_id}/end` | `strategy.run.activate` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/studio/overview` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/studio/research` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/studio/research` | `strategy.edit` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/studio/strategies` | `strategy.edit` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/studio/structures` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/studio/structures` | `trading.order.place` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/studio/structures/{run_id}/adjust` | `trading.order.place` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/studio/structures/{run_id}/close` | `trading.order.place` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/studio/structures/{run_id}/resolve` | `risk.approve` | RISK_APPROVER |
| GET | `/api/studio/versions/{version_id}` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/studio/versions/{version_id}/definition` | `strategy.edit` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/studio/versions/{version_id}/go-live` | `strategy.run.propose` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/studio/versions/{version_id}/next` | `strategy.edit` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/studio/versions/{version_id}/preview` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/studio/versions/{version_id}/revisions/{number}` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/studio/versions/{version_id}/to-graph` | `strategy.edit` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/studio/versions/{version_id}/validate` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/adapters` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/algorithms` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/assigned-books` | `portfolio.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/backtests` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/backtests` | `strategy.backtest` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/backtests/compare` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/backtests/{run_id}` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/chart/data` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/decision/ai-status` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/decision/trace` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/trading/deployments/{deployment_id}/pilot` | `strategy.run.activate` | RISK_APPROVER |
| GET | `/api/trading/desks` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/desks` | `strategy.edit` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/desks/catalogue` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/desks/check-program` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/desks/engine-strategy` | `strategy.edit` | TRADING_OPS |
| POST | `/api/trading/desks/import/{number}` | `strategy.edit` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/desks/library-strategy` | `strategy.edit` | TRADING_OPS |
| POST | `/api/trading/desks/plan` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| DELETE | `/api/trading/desks/{desk_id}` | `strategy.edit` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/desks/{desk_id}` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/trading/desks/{desk_id}` | `strategy.edit` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/desks/{desk_id}/apply` | `trading.desk.run` | RISK_APPROVER |
| POST | `/api/trading/desks/{desk_id}/decide` | `strategy.edit` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/desks/{desk_id}/decisions` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/desks/{desk_id}/discard` | `strategy.edit` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/desks/{desk_id}/emergency` | `trading.desk.run` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/desks/{desk_id}/flow` | `strategy.edit` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/desks/{desk_id}/flow/stream` | `strategy.edit` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/desks/{desk_id}/ideas` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/desks/{desk_id}/pause` | `trading.desk.run` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/desks/{desk_id}/pipeline` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/desks/{desk_id}/promote` | `strategy.edit\|strategy.version.approve` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/desks/{desk_id}/results/{tab}` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/desks/{desk_id}/resume` | `trading.desk.run` | RISK_APPROVER |
| GET | `/api/trading/desks/{desk_id}/review` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| DELETE | `/api/trading/desks/{desk_id}/runs/{deployment_id}` | `trading.desk.run` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/desks/{desk_id}/start` | `trading.desk.run` | RISK_APPROVER |
| POST | `/api/trading/desks/{desk_id}/stop` | `trading.desk.run` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/desks/{desk_id}/test` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/desks/{desk_id}/test` | `strategy.edit` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/desks/{desk_id}/validate` | `strategy.edit` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/drift` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/e2e-checks` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/e2e-checks` | `strategy.backtest` | TRADING_OPS |
| GET | `/api/trading/e2e-checks/{run_id}` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/ei/catalogue` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/ei/check` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/ei/evaluate` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/ei/profiles` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/ei/profiles` | `trading.order.place` | RISK_APPROVER, TRADING_OPS |
| PUT | `/api/trading/ei/profiles/{profile_id}` | `trading.order.place` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/ei/profiles/{profile_id}/archive` | `trading.order.place` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/execution/algos` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/execution/algos` | `trading.order.place` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/execution/algos-tick` | `trading.order.place` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/execution/algos/{parent_id}` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/execution/algos/{parent_id}/{action}` | `trading.order.place` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/execution/decisions/{intent_id}/decline` | `trading.order.place` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/execution/decisions/{intent_id}/execute` | `trading.order.place` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/execution/dispatch` | `trading.order.place` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/execution/flow` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/execution/policies` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/trading/execution/policies/{deployment_id}` | `risk.limit.edit` | RISK_APPROVER |
| GET | `/api/trading/execution/status` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/fills` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/formulas` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/fx-rates` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/trading/fx-rates` | `ops.fees` | RISK_APPROVER |
| DELETE | `/api/trading/fx-rates/{base}/{quote}` | `ops.fees` | RISK_APPROVER |
| GET | `/api/trading/governance` | `org.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/trading/governance/{key}` | `org.settings.edit` | RISK_APPROVER |
| GET | `/api/trading/intelligence-stages` | `org.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/trading/intelligence-stages` | `org.settings.edit` | RISK_APPROVER |
| GET | `/api/trading/intents` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/operate` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/optimisations` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/optimisations` | `strategy.backtest` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/optimisations/{run_id}` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/orders` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/orders` | `trading.order.place` | TRADING_OPS |
| GET | `/api/trading/orders/{order_id}` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/orders/{order_id}/cancel` | `trading.order.cancel` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/orders/{order_id}/check-broker` | `risk.approve` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/orders/{order_id}/modify` | `trading.order.place` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/orders/{order_id}/release` | `risk.approve` | RISK_APPROVER |
| POST | `/api/trading/orders/{order_id}/resolve` | `risk.approve` | RISK_APPROVER |
| POST | `/api/trading/orders/{order_id}/resolve-replace` | `risk.approve` | RISK_APPROVER |
| GET | `/api/trading/overview` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/paper-accounts` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/paper-accounts` | `account.edit` | TRADING_OPS |
| GET | `/api/trading/paper-accounts/{account_id}` | `account.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/trading/paper-accounts/{account_id}` | `account.edit` | TRADING_OPS |
| POST | `/api/trading/paper-accounts/{account_id}/archive` | `account.edit` | TRADING_OPS |
| POST | `/api/trading/paper-accounts/{account_id}/clone` | `account.edit` | TRADING_OPS |
| PUT | `/api/trading/paper-accounts/{account_id}/funds` | `account.edit` | TRADING_OPS |
| GET | `/api/trading/performance` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/performance/returns/{account_id}` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/portfolio/accounts` | `portfolio.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/trading/portfolio/accounts/{account_id}/capital` | `portfolio.allocate` | RISK_APPROVER |
| GET | `/api/trading/portfolio/accounts/{account_id}/capital-events` | `portfolio.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/portfolio/allocate` | `portfolio.allocate` | RISK_APPROVER |
| GET | `/api/trading/portfolio/attribution` | `portfolio.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/portfolio/copy-links` | `portfolio.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/portfolio/copy-links` | `portfolio.allocate` | RISK_APPROVER |
| DELETE | `/api/trading/portfolio/copy-links/{link_id}` | `portfolio.allocate` | RISK_APPROVER |
| PUT | `/api/trading/portfolio/copy-links/{link_id}` | `portfolio.allocate` | RISK_APPROVER |
| PUT | `/api/trading/portfolio/deployments/{deployment_id}/allocation` | `portfolio.allocate` | RISK_APPROVER |
| GET | `/api/trading/portfolio/equity/{account_id}` | `portfolio.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/portfolio/flatten` | `risk.kill.switch` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/portfolio/legs` | `portfolio.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/portfolio/partitions` | `portfolio.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/portfolio/partitions` | `portfolio.allocate` | RISK_APPROVER |
| DELETE | `/api/trading/portfolio/partitions/{partition_id}` | `portfolio.allocate` | RISK_APPROVER |
| PUT | `/api/trading/portfolio/partitions/{partition_id}` | `portfolio.allocate` | RISK_APPROVER |
| GET | `/api/trading/portfolio/positions` | `portfolio.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/posttrade/breaks` | `portfolio.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/posttrade/breaks/{break_id}` | `ops.reconcile` | RISK_APPROVER |
| GET | `/api/trading/posttrade/broker/{account_id}` | `portfolio.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/posttrade/broker/{account_id}/read` | `ops.reconcile` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/posttrade/cash-anchor/{account_id}` | `ops.statements` | RISK_APPROVER |
| POST | `/api/trading/posttrade/cash-movements` | `ops.statements` | RISK_APPROVER |
| GET | `/api/trading/posttrade/cash/{account_id}` | `portfolio.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/posttrade/events` | `portfolio.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/posttrade/export/{kind}.csv` | `ops.statements` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/posttrade/journal` | `portfolio.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/posttrade/overview` | `portfolio.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/posttrade/reconcile/{account_id}` | `ops.reconcile` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/posttrade/runs` | `portfolio.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/posttrade/statement/{account_id}` | `ops.statements` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/posttrade/tca` | `portfolio.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/quickstart` | `org.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/quickstart` | `org.settings.edit` | TRADING_OPS |
| GET | `/api/trading/readiness` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/reference/corporate-actions` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/reference/corporate-actions` | `ops.corporate.actions` | RISK_APPROVER |
| GET | `/api/trading/reference/fee-schedules` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/reference/fee-schedules` | `ops.fees` | RISK_APPROVER |
| GET | `/api/trading/reference/holidays` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/reference/holidays` | `ops.corporate.actions` | RISK_APPROVER |
| GET | `/api/trading/reference/instruments/{instrument_id}/versions` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/reference/markets` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/research-campaigns` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/research-campaigns` | `strategy.backtest` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/research-campaigns/options` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/research-campaigns/preflight` | `strategy.backtest` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/research-campaigns/{campaign_id}` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/research-campaigns/{campaign_id}/control/{action}` | `strategy.backtest` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/research-campaigns/{campaign_id}/paper-draft` | `strategy.backtest` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/research-campaigns/{campaign_id}/portfolio` | `strategy.backtest` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/research-campaigns/{campaign_id}/results` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/research-campaigns/{campaign_id}/review` | `strategy.version.approve` | RISK_APPROVER |
| POST | `/api/trading/research-campaigns/{campaign_id}/shortlist` | `strategy.backtest` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/actions` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/risk/actions/{action_id}/decide` | `risk.approve` | RISK_APPROVER |
| GET | `/api/trading/risk/attribution` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/brokers` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/budgets` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/risk/budgets` | `risk.limit.edit` | RISK_APPROVER |
| DELETE | `/api/trading/risk/budgets/{budget_id}` | `risk.limit.edit` | RISK_APPROVER |
| PUT | `/api/trading/risk/budgets/{budget_id}` | `risk.limit.edit` | RISK_APPROVER |
| POST | `/api/trading/risk/budgets/{budget_id}/apply` | `risk.limit.edit` | RISK_APPROVER |
| GET | `/api/trading/risk/cases` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/risk/cases` | `risk.case.manage` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/cases/{case_id}` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/risk/cases/{case_id}` | `risk.case.manage` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/cockpit` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/concentration` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/correlation` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/decisions` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/depth` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/risk/depth` | `risk.case.manage` | TRADING_OPS |
| GET | `/api/trading/risk/events` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/explain/{decision_id}` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/exposure` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/factors` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/health` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/kill-switches` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/risk/kill-switches` | `risk.kill.switch` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/risk/kill-switches/{switch_id}/release` | `risk.kill.switch` | RISK_APPROVER |
| GET | `/api/trading/risk/limits` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/risk/limits` | `risk.limit.edit` | RISK_APPROVER |
| DELETE | `/api/trading/risk/limits/{limit_id}` | `risk.limit.edit` | RISK_APPROVER |
| PUT | `/api/trading/risk/limits/{limit_id}` | `risk.limit.edit` | RISK_APPROVER |
| GET | `/api/trading/risk/liquidity` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/models` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/risk/models` | `risk.case.manage` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/risk/monitor/run` | `risk.case.manage` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/options` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/playbooks` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/risk/playbooks` | `risk.limit.edit` | RISK_APPROVER |
| GET | `/api/trading/risk/playbooks/{code}/simulate` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| DELETE | `/api/trading/risk/playbooks/{playbook_id}` | `risk.limit.edit` | RISK_APPROVER |
| PUT | `/api/trading/risk/playbooks/{playbook_id}` | `risk.limit.edit` | RISK_APPROVER |
| POST | `/api/trading/risk/presets` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/profile` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/risk/profile` | `risk.limit.edit` | RISK_APPROVER |
| POST | `/api/trading/risk/profile/preview` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/risk/profile/{version}/apply` | `risk.limit.edit` | RISK_APPROVER |
| GET | `/api/trading/risk/reports` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/risk/reports` | `risk.case.manage` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/reports/{report_id}` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/scenarios` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/risk/scenarios` | `risk.limit.edit` | RISK_APPROVER |
| DELETE | `/api/trading/risk/scenarios/{scenario_id}` | `risk.limit.edit` | RISK_APPROVER |
| PUT | `/api/trading/risk/scenarios/{scenario_id}` | `risk.limit.edit` | RISK_APPROVER |
| GET | `/api/trading/risk/settings` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/trading/risk/settings` | `risk.limit.edit` | RISK_APPROVER |
| GET | `/api/trading/risk/span` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/trading/risk/span/params` | `risk.limit.edit` | RISK_APPROVER |
| GET | `/api/trading/risk/states` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/risk/states` | `risk.case.manage` | RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/risk/states/{state_id}/release` | `risk.approve` | RISK_APPROVER |
| GET | `/api/trading/risk/stress` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/utilisation` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/var` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/risk/whatif` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/risk/whatif` | `risk.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/routing/preview` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/runtime` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/runtime/run` | `trading.desk.run` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/settings` | `org.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/trading/settings` | `org.settings.edit` | RISK_APPROVER |
| GET | `/api/trading/setup` | `org.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/setup/landing` | `org.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/setup/overrides` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/setup/overrides/{override_id}/approve` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/setup/overrides/{override_id}/revoke` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/trading/setup/policy` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/setup/policy/approve` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/setup/policy/reject` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/setup/report` | `org.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/signal-library/blend-preview` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/signal-library/board` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/signal-library/catalogue` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/signal-library/correlation` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/signal-library/definitions` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/signal-library/definitions` | `strategy.version.approve` | RISK_APPROVER |
| DELETE | `/api/trading/signal-library/definitions/{def_id}` | `strategy.version.approve` | RISK_APPROVER |
| PUT | `/api/trading/signal-library/definitions/{def_id}` | `strategy.version.approve` | RISK_APPROVER |
| GET | `/api/trading/signal-library/events` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/signal-library/explain` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/signal-library/instrument` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/signal-library/overview` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/signal-library/research` | `strategy.edit` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/signal-library/research-all` | `strategy.edit` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/signals` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/signals` | `trading.signal.manual` | TRADING_OPS |
| GET | `/api/trading/signals/quality` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/signals/{signal_id}` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/signals/{signal_id}/cancel` | `trading.signal.manual` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/sources` | `data.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/strategies/clone-timeframe` | `strategy.edit` | TRADING_OPS |
| GET | `/api/trading/strategies/monitor` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/strategy-versions/{version_id}/evidence` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/studio/builder/nodes` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/studio/builder/preview` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/studio/builder/preview-stored` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/studio/builder/templates` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/studio/builder/templates/{template_id}` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/studio/builder/validate` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/studio/drafts` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/trading/studio/drafts/{draft_id}` | `strategy.edit` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/studio/drafts/{draft_id}/versions` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/studio/drafts/{draft_id}/versions/{number}` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/studio/drafts/{draft_id}/versions/{number}/promote` | `strategy.edit` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/studio/scan` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/studio/scan-readiness` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/studio/scan-runs` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/studio/scan-runs` | `strategy.edit` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/studio/scan-runs/profiles` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/trading/studio/scan-runs/profiles` | `strategy.edit` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/studio/scan-runs/{run_id}` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/studio/scan-runs/{run_id}/cancel` | `strategy.edit` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/studio/scan-runs/{run_id}/manifest` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/studio/scan-runs/{run_id}/results` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/studio/scan-runs/{run_id}/retry` | `strategy.edit` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/studio/scan-universe` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/studio/signal-scan` | `strategy.edit` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/topbar` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/validations` | `strategy.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/validations` | `strategy.backtest` | RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/workspaces` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| PUT | `/api/trading/workspaces` | `strategy.edit` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/workspaces/catalogue` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/workspaces/decision/{decision}` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/workspaces/snapshot` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/trading/workspaces/{number}/scan` | `trading.view` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/workspaces/{number}/scan` | `strategy.edit` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/trading/workspaces/{number}/scan/{run_id}/{action}` | `strategy.edit` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/accounts` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/auth/test` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/v1/automation/backtests` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/backtests/{backtest_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/capabilities` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/events` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/instruments` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/jobs` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/jobs/{job_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/v1/automation/jobs/{job_id}/cancel` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/jobs/{job_id}/results` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/market-data/candles` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/market-data/quotes` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/v1/automation/market-data/snapshot` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/market-data/stream` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/market-intelligence` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/market-intelligence/screener` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/openapi.json` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/orders` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/v1/automation/orders` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/v1/automation/orders/preview` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/v1/automation/orders/{order_id}/cancel` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/portfolio` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/post-trade/fills` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/risk` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/v1/automation/risk/assess` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/signals` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/v1/automation/signals` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/signals/{signal_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/strategies` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/v1/automation/strategies/evaluate` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/v1/automation/strategies/scan` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/system` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/usage` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/webhooks` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/v1/automation/webhooks` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/v1/automation/webhooks/deliveries` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/v1/automation/webhooks/deliveries/{delivery_id}/replay` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| DELETE | `/api/v1/automation/webhooks/{webhook_id}` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| POST | `/api/v1/automation/webhooks/{webhook_id}/test` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/api/workstation` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
| GET | `/health` | `AUTH` | ADMIN, OBSERVER, RISK_APPROVER, TRADING_OPS |
