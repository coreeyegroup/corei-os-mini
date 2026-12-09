"""Permission catalogue and role templates (1.33.0, DEC-182; 1.34.0 DEC-183: trading.view, risk.case.manage).

Why it exists: roles are bundles; permissions are the unit. One catalogue serves the platform team, individuals and firms,
so a five-person prop shop and a large asset manager use the same model with different role sets.
Purpose: PERMISSIONS (code → group, label), TEMPLATES (role code → name, description, permissions), PLATFORM_ROLES,
LEGACY_IMPLIED (the four umbrella permissions that keep every existing role check working: org.admin → ADMIN,
trading.operate → TRADING_OPS, risk.approve → RISK_APPROVER, org.view → OBSERVER), helpers perms_of / legacy_of.
Must never: give a tenant role a platform permission; change the meaning of an existing code (add new codes instead).
Dependencies: none. Consumers: access.service, access.decide, access_api.
Architectural position: access layer, reference data in code (organisations add their own roles in org_roles).
"""
from __future__ import annotations

GROUPS = {
    'org': 'Organisation', 'security': 'Security', 'account': 'Accounts & venues', 'trading': 'Trading', 'strategy': 'Strategies',
    'portfolio': 'Portfolio', 'risk': 'Risk', 'compliance': 'Compliance', 'ops': 'Operations', 'audit': 'Audit',
    'data': 'Data', 'integration': 'Integrations', 'platform': 'Platform (developer)',
}

PERMISSIONS: dict[str, str] = {
    'org.view': 'See the organisation (umbrella: Observer)',
    'org.admin': 'Administer the organisation (umbrella: Admin)',
    'org.settings.edit': 'Change organisation settings',
    'org.members.manage': 'Add, suspend and remove members',
    'org.roles.manage': 'Create and edit custom roles',
    'org.grants.propose': 'Propose role grants',
    'org.grants.approve': 'Approve role grants',
    'org.sod.manage': 'Edit separation-of-duty rules',
    'org.reviews.decide': 'Confirm or remove grants in access reviews',
    'org.delegations.manage': 'Grant family, delegate or advisor access to accounts',
    'org.consents.decide': 'Approve or refuse platform access requests',
    'org.notices.read': 'Read organisation notices (platform access, roll proposals)',
    'org.export': 'Export the organisation\'s records',
    'security.sessions.manage': 'End members\' sessions',
    'security.mfa.policy': 'Set the two-factor and session policy',
    'security.users.lock': 'Lock and unlock members',
    'account.view': 'See accounts, balances and positions',
    'account.connect': 'Connect brokers, FX servers and exchanges',
    'account.edit': 'Edit accounts and connections',
    'account.credentials.rotate': 'Replace or revoke API keys (never display them)',
    'trading.operate': 'Operate trading (umbrella: Trading operations)',
    'trading.view': 'See orders, fills, desks and runs',
    'trading.order.place': 'Place and amend orders',
    'trading.order.cancel': 'Cancel orders',
    'trading.desk.run': 'Start and stop desks and runs',
    'trading.signal.manual': 'Send manual signals',
    'trading.live': 'Trade real money (live accounts)',
    'strategy.view': 'See strategies and results',
    'strategy.edit': 'Create and edit strategies',
    'strategy.backtest': 'Run backtests and research',
    'strategy.version.approve': 'Approve strategy versions',
    'strategy.run.propose': 'Propose runs',
    'strategy.run.activate': 'Activate runs',
    'portfolio.view': 'See the portfolio and P&L',
    'portfolio.allocate': 'Set allocations and targets',
    'portfolio.rebalance': 'Rebalance books',
    'risk.view': 'See risk',
    'risk.approve': 'Approve as risk (umbrella: Risk approver)',
    'risk.limit.edit': 'Create and tighten limits',
    'risk.limit.loosen': 'Loosen limits (second person)',
    'risk.kill.switch': 'Use kill switches',
    'risk.live.approve': 'Approve live trading',
    'risk.case.manage': 'Open and work risk cases, reports and monitors',
    'compliance.view': 'See compliance',
    'compliance.rules.edit': 'Edit compliance rules and restricted lists',
    'compliance.reports': 'Produce regulatory reports',
    'compliance.surveillance': 'Review surveillance alerts',
    'ops.reconcile': 'Reconcile with brokers',
    'ops.statements': 'Produce statements',
    'ops.corporate.actions': 'Process corporate actions',
    'ops.fees': 'Maintain fee schedules',
    'audit.view': 'Read the audit trail',
    'audit.export': 'Export the audit trail (watermarked)',
    'data.view': 'See market data',
    'data.import': 'Import data',
    'integration.keys.manage': 'Manage automation API keys',
    'platform.tenants.manage': 'Create, suspend and configure organisations',
    'platform.settings.edit': 'Change platform settings, ceilings and onboarding',
    'platform.enter.any': 'Enter any organisation',
    'platform.users.manage': 'Manage every user and platform role',
    'platform.release': 'Releases and updates',
    'platform.database': 'Database administration',
    'platform.catalogue.edit': 'Edit instruments, providers, templates',
    'platform.feeds.manage': 'Manage market-data feeds and bridges',
    'platform.kill.system': 'System-wide kill switch',
    'platform.access.log': 'Read the platform access log',
    'platform.compliance.reports': 'Cross-organisation regulatory reports',
    'platform.security.incident': 'Incident mode, lock organisations and users',
    'platform.jurisdictions.edit': 'Edit jurisdiction rule profiles',
}

TENANT_PERMS = frozenset(p for p in PERMISSIONS if not p.startswith('platform.'))
PLATFORM_PERMS = frozenset(p for p in PERMISSIONS if p.startswith('platform.'))
LEGACY_IMPLIED = {'org.admin': 'ADMIN', 'trading.operate': 'TRADING_OPS', 'risk.approve': 'RISK_APPROVER', 'org.view': 'OBSERVER'}


def _p(*prefixes: str, plus: tuple[str, ...] = (), minus: tuple[str, ...] = ()) -> frozenset[str]:
    out = {p for p in TENANT_PERMS if any(p == x or p.startswith(x + '.') for x in prefixes)} | set(plus)
    return frozenset(out - set(minus))


_VIEW = ('org.view', 'account.view', 'portfolio.view', 'strategy.view', 'risk.view', 'data.view', 'trading.view')
TEMPLATES: dict[str, dict] = {
    'OWNER': {'name': 'Owner', 'kind': 'BOTH', 'description': 'Every permission inside the organisation.', 'permissions': TENANT_PERMS},
    'FIRM_ADMIN': {'name': 'Firm admin', 'kind': 'FIRM', 'description': 'Users, roles, grants, settings, connections.',
                   'permissions': _p('org', 'account', plus=_VIEW + ('security.users.lock', 'audit.view', 'integration.keys.manage'),
                                     minus=('org.grants.approve',))},
    'SECURITY_OFFICER': {'name': 'Security officer', 'kind': 'FIRM', 'description': 'MFA policy, sessions, lock users, approve grants.',
                         'permissions': _p('security', plus=('org.view', 'org.grants.approve', 'org.reviews.decide', 'org.consents.decide',
                                                             'org.notices.read', 'audit.view', 'audit.export'))},
    'PORTFOLIO_MANAGER': {'name': 'Portfolio manager', 'kind': 'FIRM', 'description': 'Allocation, strategy approval for their books, rebalance.',
                          'permissions': _p('portfolio', plus=_VIEW + ('strategy.version.approve', 'strategy.run.propose', 'trading.operate'))},
    'TRADER': {'name': 'Trader', 'kind': 'FIRM', 'description': 'Orders, desks, manual signals.',
               'permissions': _p('trading', plus=_VIEW + ('strategy.run.propose',))},
    'QUANT': {'name': 'Quant / researcher', 'kind': 'FIRM', 'description': 'Strategies, backtests, research; no live runs.',
              'permissions': _p('strategy', 'data', plus=_VIEW, minus=('strategy.run.activate', 'strategy.version.approve'))},
    'RISK_MANAGER': {'name': 'Risk manager', 'kind': 'FIRM', 'description': 'Limits, kill switches, approvals, live runs.',
                     'permissions': _p('risk', plus=_VIEW + ('strategy.run.activate', 'strategy.version.approve', 'trading.order.cancel', 'trading.desk.run',
                                                              'audit.view'))},
    'COMPLIANCE': {'name': 'Compliance', 'kind': 'FIRM', 'description': 'Rules, restricted lists, surveillance, reports; reads all trading.',
                   'permissions': _p('compliance', plus=_VIEW + ('audit.view', 'audit.export'))},
    'OPERATIONS': {'name': 'Operations / back office', 'kind': 'FIRM', 'description': 'Reconciliation, statements, corporate actions, fees.',
                   'permissions': _p('ops', plus=_VIEW + ('trading.order.cancel', 'data.import'))},
    'AUDITOR': {'name': 'Auditor / viewer', 'kind': 'BOTH', 'description': 'Read-only in scope; exports watermarked.',
                'permissions': frozenset(_VIEW + ('audit.view', 'audit.export', 'compliance.view'))},
    'FAMILY_VIEWER': {'name': 'Family viewer', 'kind': 'INDIVIDUAL', 'description': 'Sees the shared accounts only.',
                      'permissions': frozenset(('org.view', 'account.view', 'portfolio.view'))},
    'DELEGATE_TRADER': {'name': 'Delegate trader', 'kind': 'INDIVIDUAL', 'description': 'Trades the shared accounts within their limits.',
                        'permissions': frozenset(('org.view', 'account.view', 'portfolio.view', 'trading.view', 'trading.operate', 'trading.order.place',
                                                   'trading.order.cancel'))},
    # The four roles of releases before 1.33.0, kept as templates so existing people keep exactly what they had.
    'ADMIN': {'name': 'Admin (classic)', 'kind': 'LEGACY', 'description': 'The classic administrator role.',
              'permissions': _p('org', 'account', 'security', plus=_VIEW + ('audit.view', 'audit.export', 'integration.keys.manage'))},
    'TRADING_OPS': {'name': 'Trading operations (classic)', 'kind': 'LEGACY', 'description': 'The classic trading role.',
                    'permissions': _p('trading', 'strategy', 'data', 'ops', plus=_VIEW, minus=('strategy.run.activate', 'strategy.version.approve'))},
    'RISK_APPROVER': {'name': 'Risk approver (classic)', 'kind': 'LEGACY', 'description': 'The classic risk role.',
                      'permissions': _p('risk', 'compliance', plus=_VIEW + ('strategy.run.activate', 'strategy.version.approve', 'trading.order.cancel', 'audit.view'))},
    'OBSERVER': {'name': 'Observer (classic)', 'kind': 'LEGACY', 'description': 'The classic read-only role.', 'permissions': frozenset(_VIEW + ('audit.view',))},
}

# 1.35.0 (DEC-184): what each role means to the people who pick it — shown on role cards and person pages.
ROLE_TEXT: dict[str, dict] = {
    'OWNER': {'summary': 'Everything in the organisation, including adding admins.', 'can': ['Every action and setting'],
              'cannot': ['Nothing withheld: keep to one or two people']},
    'FIRM_ADMIN': {'summary': 'Runs the team and the broker connections.', 'can': ['Add and remove people', 'Assign roles', 'Connect brokers and accounts', 'Change settings'],
                   'cannot': ['Approve own role grants', 'Trade (unless also a Trader)']},
    'SECURITY_OFFICER': {'summary': 'Guards sign-in and approves access.', 'can': ['Approve role grants', 'Two-factor and session policy', 'Lock people', 'Access reviews'],
                         'cannot': ['Trade', 'Change strategies']},
    'PORTFOLIO_MANAGER': {'summary': 'Allocates capital and approves strategies for the books.', 'can': ['Allocate and rebalance', 'Approve strategy versions', 'Propose runs'],
                          'cannot': ['Edit risk limits']},
    'TRADER': {'summary': 'Trades the accounts given.', 'can': ['Place, change and cancel orders', 'Start and stop desks', 'Send manual signals'],
               'cannot': ['Edit limits', 'Approve strategies', 'Add people']},
    'QUANT': {'summary': 'Builds and tests strategies.', 'can': ['Create and edit strategies', 'Backtests and research', 'Import data'],
              'cannot': ['Place orders', 'Start live runs']},
    'RISK_MANAGER': {'summary': 'Sets limits and controls live trading.', 'can': ['Set and tighten limits', 'Kill switches', 'Approve live runs', 'Release halts'],
                     'cannot': ['Place new orders']},
    'COMPLIANCE': {'summary': 'Rules, restricted lists and reports.', 'can': ['Edit compliance rules', 'Reports and surveillance', 'Read all trading'],
                   'cannot': ['Trade']},
    'OPERATIONS': {'summary': 'Back office: reconciliation and statements.', 'can': ['Reconcile with brokers', 'Statements, fees, corporate actions', 'Cancel orders'],
                   'cannot': ['Place orders', 'Edit strategies']},
    'AUDITOR': {'summary': 'Reads everything in scope.', 'can': ['Read accounts, trading, risk and audit', 'Export (watermarked)'], 'cannot': ['Change anything']},
    'FAMILY_VIEWER': {'summary': 'Sees the shared accounts.', 'can': ['See balances, positions and P&L of shared accounts'], 'cannot': ['Trade', 'Change anything']},
    'DELEGATE_TRADER': {'summary': 'Trades the shared accounts within limits.', 'can': ['Place and cancel orders on shared accounts'],
                        'cannot': ['Move money', 'Change settings']},
    'ADMIN': {'summary': 'Classic administrator (from before organisations).', 'can': ['People, settings, connections'], 'cannot': ['Trade unless also Trading operations']},
    'TRADING_OPS': {'summary': 'Classic trading operations role.', 'can': ['Orders, desks, strategies, operations'], 'cannot': ['Approve live runs']},
    'RISK_APPROVER': {'summary': 'Classic risk approver role.', 'can': ['Limits, approvals, live runs'], 'cannot': ['Add people']},
    'OBSERVER': {'summary': 'Classic read-only role.', 'can': ['Read'], 'cannot': ['Change anything']},
}

PLATFORM_ROLES: dict[str, dict] = {
    'PLATFORM_OWNER': {'name': 'Developer / platform owner', 'description': 'Every access and every control, in every organisation.',
                       'permissions': PLATFORM_PERMS, 'inside': 'OWNER'},
    'PLATFORM_ENGINEER': {'name': 'Platform engineer', 'description': 'Releases, database, feeds, catalogue.',
                          'permissions': frozenset(('platform.release', 'platform.database', 'platform.feeds.manage', 'platform.catalogue.edit',
                                                    'platform.access.log')), 'inside': None},
    'PLATFORM_OPERATIONS': {'name': 'Platform operations', 'description': 'Operates inside any organisation.',
                            'permissions': frozenset(('platform.enter.any', 'platform.access.log', 'platform.kill.system')), 'inside': 'OWNER'},
    'PLATFORM_SUPPORT': {'name': 'Platform support', 'description': 'Reads any organisation to help its people.',
                         'permissions': frozenset(('platform.enter.any',)), 'inside': 'AUDITOR'},
    'PLATFORM_SECURITY': {'name': 'Platform security', 'description': 'Sessions, locks, incident mode, audit everywhere.',
                          'permissions': frozenset(('platform.enter.any', 'platform.security.incident', 'platform.users.manage',
                                                    'platform.access.log')), 'inside': 'AUDITOR'},
    'PLATFORM_COMPLIANCE': {'name': 'Platform compliance', 'description': 'Regulatory reports across organisations and jurisdictions.',
                            'permissions': frozenset(('platform.compliance.reports', 'platform.access.log', 'platform.enter.any')), 'inside': 'AUDITOR'},
}

DUTY_SET_CHOICES = ('FULL', 'LEAN', 'SINGLE_OWNER', 'INDIVIDUAL', 'CUSTOM')
SELF_APPROVAL_MODES = ('SECOND_PERSON', 'COOLING_OFF', 'PAPER_ONLY', 'DAILY_REVIEW')
TRANSPARENCY = ('OPEN', 'NOTIFY', 'CONSENT')
ONBOARDING_MODES = ('owner_family', 'in_house', 'invited_firms', 'public_individuals', 'public_firms')


def platform_perms(platform_roles) -> frozenset[str]:
    out: set[str] = set()
    for r in platform_roles or ():
        out |= PLATFORM_ROLES.get(r, {}).get('permissions', frozenset())
    if 'PLATFORM_OWNER' in (platform_roles or ()):
        out |= PLATFORM_PERMS
    return frozenset(out)


def legacy_of(perms) -> frozenset[str]:
    return frozenset(role for perm, role in LEGACY_IMPLIED.items() if perm in perms)


def public() -> dict:
    return {'groups': GROUPS, 'permissions': [{'code': c, 'label': l, 'group': c.split('.')[0]} for c, l in PERMISSIONS.items()],
            'templates': [{'code': c, 'name': t['name'], 'kind': t['kind'], 'description': t['description'], **ROLE_TEXT.get(c, {}),
                           'permissions': sorted(t['permissions'])} for c, t in TEMPLATES.items()],
            'platform_roles': [{'code': c, 'name': r['name'], 'description': r['description'], 'permissions': sorted(r['permissions']),
                                'inside': r['inside']} for c, r in PLATFORM_ROLES.items()],
            'duty_sets': DUTY_SET_CHOICES, 'self_approval_modes': SELF_APPROVAL_MODES, 'transparency': TRANSPARENCY,
            'onboarding_modes': ONBOARDING_MODES}
