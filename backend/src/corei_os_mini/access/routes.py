"""Fine permission for every endpoint (1.34.0, DEC-183).

Why it exists: every API action answers to one permission from the catalogue, so a firm can give a person exactly the
duties it means (a trader places orders but does not edit limits; a quant edits strategies but does not trade; an
auditor reads). The four classic roles keep exactly the reach they had: their permission sets are derived from the
endpoints each classic role could call before (their route guards), so nobody gains or loses anything by this change.
Purpose: required(method, path) → permission code or AUTH (signed in only); RULES (ordered, first match wins);
classic_permissions() → {classic role: permissions} derived from the routes; routes_table() for the completeness test
and the Access screen.
check(route, method, fine, classic) → ('AUTH'|'PERMISSION'|'CLASSIC'|'DENY', permission). A rule may name alternatives
('a|b': any of them), used where a platform permission also opens a platform-wide screen.
Must never: leave an endpoint without a decision (the test fails); widen or narrow a classic role (a classic holder passes
exactly where its route guard let it); let a duty role reach an endpoint whose permission it does not hold.
Dependencies: access.catalogue; the FastAPI app (read lazily). Consumers: operator_auth.session_user, access.service.
Architectural position: access layer.
"""
from __future__ import annotations

import re
from functools import lru_cache

from . import catalogue as cat

AUTH = 'AUTH'
R, W = frozenset({'GET'}), frozenset({'POST', 'PUT', 'DELETE', 'PATCH'})
ANY = R | W
CLASSIC = ('ADMIN', 'TRADING_OPS', 'RISK_APPROVER', 'OBSERVER')

# (methods, path pattern, permission) — first match wins. Patterns match FastAPI path templates.
RULES: list[tuple[frozenset[str], str, str]] = [
    # signed in only: own session, own preferences, the access module (it checks its own permissions), automation keys
    (ANY, r'^/$|^/health$|^/api/(operator|workstation)(/|$)', AUTH),
    (ANY, r'^/api/access/', AUTH),
    (ANY, r'^/api/notifications/', AUTH),
    (ANY, r'^/api/manual(/|$)', AUTH),   # 1.44.0: the manual filters each page and block for the person itself   # 1.43.0: the notifications API checks the person, owner or platform itself
    (ANY, r'^/api/(v1|research/v1|bridge-enroll|oauth)/', AUTH),
    (W, r'^/api/config/approvals/\{request_id\}/withdraw$', AUTH),
    # endpoints whose handler decides by permission itself (Principal.may: duty permission or the classic roles)
    (W, r'^/api/trading/setup/(policy|overrides)|^/api/trading/risk/presets$|^/api/config/execution-controls/|'
        r'^/api/config/deployments/\{deployment_id\}/\{action\}$', AUTH),
    (W, r'^/api/trading/desks/\{desk_id\}/promote$|^/api/calc/graphs/\{code\}/versions/', 'strategy.edit|strategy.version.approve'),
    # platform-wide screens (also behind the platform gate)
    (ANY, r'^/api/admin/db(/|$)', 'org.admin|platform.database'),
    (ANY, r'^/api/infra(/|$)', 'org.admin|platform.release|platform.feeds.manage'),
    (ANY, r'^/api/config/update', 'org.admin|platform.release'),
    (ANY, r'^/api/admin/(users|user-account-options)', 'org.members.manage|platform.users.manage'),
    (W, r'^/api/(md|bridge)/', 'data.import|platform.feeds.manage'),
    (W, r'^/api/config/(platform-mode|policies|execution-controls)', 'org.settings.edit'),
    # accounts, connections, venues, credentials
    # previews and calculations that change nothing
    (W, r'^/api/(oc/order-check|oc/basket/preview|trading/decision/trace|trading/ei/(check|evaluate))$', 'trading.view'),
    (W, r'^/api/(oc/(payoff|plan|select|intel)|oc/selector/(backtest|report)|intel/rules/preview)$|^/api/demo/', 'data.view'),
    (W, r'^/api/(calc|studio|strategy-intel/options|trading/studio|trading/signal-library)(/.*)?/(validate|preview|preview-stored|parity|evaluate|'
        r'describe|guided|contract|blend-preview|scan-readiness)$|^/api/trading/desks/(plan|check-program)$|^/api/calc/(validate|preview|parity)$', 'strategy.view'),
    (W, r'^/api/config/bridge-nodes/\{node_id\}/check$', 'account.view'),
    (W, r'^/api/studio/structures/\{run_id\}/resolve$', 'risk.approve'),
    (W, r'^/api/strategy-intel/portfolio/proposals/\{proposal_id\}/decide$', 'portfolio.allocate'),
    (W, r'^/api/trading/research-campaigns/\{campaign_id\}/review$|^/api/calc/bindings|^/api/trading/signal-library/definitions',
        'strategy.version.approve'),
    (W, r'/broker-login/|/token$|/new-token$|/credentials?$|/push-token', 'account.credentials.rotate'),
    (W, r'^/api/config/(connections|mt5|bridge-nodes|upstox|venues|adapters)', 'account.connect'),
    (W, r'^/api/config/accounts/\{account_id\}/order-check', 'account.view'),
    (W, r'^/api/config/accounts/\{account_id\}/(read-from-broker|mt5-latency|mt5-addresses)', 'account.connect'),
    (W, r'^/api/config/\{entity\}', 'account.edit'),
    (W, r'^/api/config/accounts', 'account.edit'),
    (W, r'^/api/trading/paper-accounts', 'account.edit'),
    (W, r'^/api/config/integrations/ask', 'data.view'),
    (W, r'^/api/config/integrations', 'integration.keys.manage'),
    (W, r'^/api/config/alerts', 'org.settings.edit'),
    (W, r'^/api/config/approvals', 'risk.approve'),
    (W, r'^/api/config/live-readiness', 'risk.live.approve'),
    # strategies, versions, runs
    (frozenset({'DELETE'}), r'^/api/config/strategies/\{strategy_id\}$', 'org.admin'),   # 1.37.0: permanent delete (never-traded only)
    (W, r'^/api/config/strategy-versions/\{[a-z_]+\}/(approve|reject|retire|transition)', 'strategy.version.approve'),
    (W, r'^/api/config/(strategies|strategy-versions)', 'strategy.edit'),
    (W, r'^/api/config/deployments/\{deployment_id\}/(transition|activate)', 'strategy.run.activate'),
    (W, r'^/api/config/deployments', 'strategy.run.propose'),
    (W, r'^/api/studio/versions/\{[a-z_]+\}/go-live', 'strategy.run.propose'),
    (W, r'^/api/studio/(deployments|overrides)', 'strategy.run.activate'),
    (W, r'^/api/studio/structures', 'trading.order.place'),
    (W, r'^/api/strategy-intel/challengers', 'strategy.run.propose'),
    (W, r'^/api/strategy-intel/settings', 'org.settings.edit'),
    (W, r'^/api/strategy-intel/cases/\{[a-z_]+\}/(waivers|waive|gates)', 'risk.approve'),
    (W, r'^/api/strategy-intel/(research|monitor)', 'strategy.backtest'),
    (W, r'^/api/(studio|strategy-intel|calc)', 'strategy.edit'),
    (W, r'^/api/trading/(backtests|optimisations|research-campaigns|validations|e2e-checks|performance|drift)', 'strategy.backtest'),
    (W, r'^/api/trading/(studio|strategies|strategy-versions|signal-library|formulas|algorithms)', 'strategy.edit'),
    (W, r'^/api/trading/runtime/', 'trading.desk.run'),
    (W, r'^/api/trading/deployments/\{deployment_id\}/pilot', 'strategy.run.activate'),
    # 1.39.0: Instrument cockpit and Command view
    (W, r'^/api/cockpit/settings$', 'org.settings.edit'),
    (W, r'^/api/cockpit/truth/cells/\{cell_id\}/library$', 'strategy.edit'),   # 1.43.1: adds a signal definition
    (W, r'^/api/cockpit/truth/cells/\{cell_id\}/status$', 'strategy.backtest'),   # Production also needs strategy.version.approve (handler)
    (W, r'^/api/cockpit/truth', 'strategy.backtest'),
    (W, r'^/api/cockpit/decisions/\{decision_id\}/(approve|reject)$', 'trading.order.place'),
    (W, r'^/api/cockpit/protection/\{step_id\}/resolve$', 'trading.order.place'),   # 1.48.0: confirm or leave the stop after TP1
    (W, r'^/api/cockpit/(watches|tick)', 'strategy.run.activate'),
    (R, r'^/api/cockpit', 'strategy.view'),
    (W, r'^/api/command/views', AUTH),
    (R, r'^/api/command', 'trading.view'),
    # desks (My workspaces)
    (W, r'^/api/trading/(desks|workspaces)/\{[a-z_]+\}/(start|resume|apply|pause|stop|emergency|runs)', 'trading.desk.run'),
    (W, r'^/api/trading/(desks|workspaces)', 'strategy.edit'),
    # orders and execution
    (W, r'^/api/trading/orders$', 'trading.order.place'),
    (W, r'^/api/trading/orders/\{order_id\}/cancel$', 'trading.order.cancel'),
    (W, r'^/api/trading/orders/\{order_id\}/modify$', 'trading.order.place'),
    (W, r'^/api/trading/orders/', 'risk.approve'),   # resolve an unknown outcome, release, broker check
    (W, r'^/api/trading/execution/policies', 'risk.limit.edit'),
    (W, r'^/api/trading/(execution|decision|operate|routing|ei)', 'trading.order.place'),
    (W, r'^/api/trading/signals', 'trading.signal.manual'),
    (W, r'^/api/oc/(basket|baskets|exit-all|order-check)', 'trading.order.place'),
    # risk
    (W, r'^/api/trading/portfolio/flatten|^/api/trading/risk/kill-switches', 'risk.kill.switch'),
    (W, r'^/api/trading/risk/(whatif|profile/preview)', 'risk.view'),
    (W, r'^/api/trading/risk/(limits|budgets|profile|scenarios|span|settings|playbooks|presets|factors)', 'risk.limit.edit'),
    (W, r'^/api/trading/risk/(states/\{state_id\}/release|actions)', 'risk.approve'),
    (W, r'^/api/trading/risk', 'risk.case.manage'),
    # portfolio
    (W, r'^/api/trading/portfolio/(allocate|deployments|partitions|copy-links|accounts)', 'portfolio.allocate'),
    (W, r'^/api/trading/portfolio', 'portfolio.rebalance'),
    # operations / post-trade / reference data
    (W, r'^/api/trading/posttrade/(reconcile|broker|breaks)', 'ops.reconcile'),
    (W, r'^/api/trading/posttrade', 'ops.statements'),
    (ANY, r'^/api/trading/posttrade/(statement|export)', 'ops.statements'),
    (W, r'^/api/trading/reference/fee-schedules', 'ops.fees'),
    (W, r'^/api/trading/reference', 'ops.corporate.actions'),
    (W, r'^/api/trading/fx-rates', 'ops.fees'),
    # organisation settings and compliance
    (W, r'^/api/trading/(setup|settings|governance|quickstart|intelligence-stages)', 'org.settings.edit'),
    (W, r'^/api/governance', 'compliance.reports'),
    (R, r'^/api/governance', 'compliance.view'),
    (ANY, r'^/api/config/(audit|export)', 'audit.view'),
    # market data and intelligence
    (W, r'^/api/(md|intel|oc|market-data|demo|paper-runs)', 'data.import'),
    # reads
    (R, r'^/api/trading/risk', 'risk.view'),
    (R, r'^/api/trading/(portfolio|posttrade|assigned-books)', 'portfolio.view'),
    (R, r'^/api/trading/(orders|fills|execution|intents|signals|desks|workspaces|ei|decision|routing|runtime|operate|topbar|overview|readiness)', 'trading.view'),
    (R, r'^/api/config/(accounts|connections|bridge-nodes|mt5|venues|adapters|upstox|network|health|tree|summary|overview|\{entity\}|\{owner\}|instruments)', 'account.view'),
    (R, r'^/api/trading/paper-accounts', 'account.view'),
    (R, r'^/api/config/(integrations)', 'org.view'),
    (R, r'^/api/(studio|strategy-intel|calc)|^/api/config/(strategies|strategy-versions|deployments|algorithms)|'
        r'^/api/trading/(strategies|strategy-versions|studio|backtests|optimisations|research-campaigns|validations|e2e-checks|'
        r'performance|drift|signal-library|formulas|algorithms|deployments)', 'strategy.view'),
    (R, r'^/api/(md|intel|oc|market-data|demo|paper-runs)|^/api/trading/(chart|reference|sources|fx-rates|adapters)', 'data.view'),
    (R, r'^/api/', 'org.view'),
    # remaining writes by area
    (W, r'^/api/trading/', 'trading.operate'),
    (W, r'^/api/config/', 'org.settings.edit'),
]
_COMPILED = [(m, re.compile(p), perm) for m, p, perm in RULES]


def required(method: str, path: str) -> str | None:
    for methods, rx, perm in _COMPILED:
        if method in methods and rx.search(path):
            return perm
    return None


def _routes():
    """Every endpoint with its full path, methods and dependencies (FastAPI includes routers lazily)."""
    from ..api import app

    def walk(rs):
        for r in rs:
            if hasattr(r, 'effective_route_contexts'):
                yield from walk(r.effective_route_contexts())
            elif hasattr(r, 'dependant') and getattr(r, 'methods', None):
                yield r
            elif hasattr(r, 'routes'):
                yield from walk(r.routes)
    return list(walk(app.router.routes))


def _classic_of(route) -> frozenset[str]:
    """The classic roles the route's guards allowed (intersection of every require_role on it; none = everyone)."""
    sets: list[frozenset[str]] = []

    def walk(dep):
        c = getattr(dep.call, 'classic_roles', None)
        if c:
            sets.append(frozenset(c))
        for d in dep.dependencies:
            walk(d)
    walk(route.dependant)
    if not sets:
        return frozenset(CLASSIC)
    out = frozenset(CLASSIC)
    for s in sets:
        out &= s
    return out


def routes_table() -> list[dict]:
    rows = []
    for r in _routes():
        for m in sorted(set(r.methods) - {'HEAD', 'OPTIONS'}):
            rows.append({'method': m, 'path': r.path, 'permission': required(m, r.path), 'classic': sorted(_classic_of(r))})
    return rows


_CLASSIC_CACHE: dict[int, frozenset[str]] = {}


def _classic_cached(route) -> frozenset[str]:
    key = id(route)
    if key not in _CLASSIC_CACHE:
        _CLASSIC_CACHE[key] = _classic_of(route)
    return _CLASSIC_CACHE[key]


def check(route, method: str, fine: frozenset[str], classic: frozenset[str]) -> tuple[str, str | None]:
    """AUTH: the endpoint needs only a session (it checks its own rules); PERMISSION: a duty role holds the permission;
    CLASSIC: a classic role its guard always allowed; DENY otherwise."""
    perm = required(method, route.path)
    if perm is None or perm == AUTH:
        return 'AUTH', perm
    if any(p in fine for p in perm.split('|')):
        return 'PERMISSION', perm
    if classic and classic & _classic_cached(route):
        return 'CLASSIC', perm
    return 'DENY', perm.split('|')[0]


def may(items: list[tuple[str, str]], fine: frozenset[str], classic: frozenset[str]) -> list[dict]:
    """1.48.0 (AC-03): for each (method, route path as declared, e.g. /api/trading/orders/{order_id}/cancel), whether
    this person passes the endpoint's permission check — the same check() the request itself goes through, so a screen
    can show a button exactly when the server would accept the click. Account scope and an endpoint's own extra rules
    (four-eyes, limits) are decided at the click, as before. Unknown routes answer allowed = None."""
    table = {(m, r.path): r for r in _routes() for m in r.methods or ()}
    out = []
    for method, path in items:
        route = table.get((method.upper(), path))
        if route is None:
            out.append({'method': method.upper(), 'path': path, 'allowed': None, 'permission': None})
            continue
        verdict, permission = check(route, method.upper(), fine, classic)
        out.append({'method': method.upper(), 'path': path, 'allowed': verdict != 'DENY', 'permission': permission if permission != AUTH else None,
                    'label': cat.PERMISSIONS.get(permission) if permission else None})
    return out


@lru_cache(maxsize=1)
def classic_permissions() -> dict[str, frozenset[str]]:
    """Each classic role keeps exactly the endpoints it could call: the permissions those endpoints now require."""
    out: dict[str, set[str]] = {r: set() for r in CLASSIC}
    for row in routes_table():
        p = (row['permission'] or '').split('|')[0]
        if p in cat.TENANT_PERMS:
            for role in row['classic']:
                out[role].add(p)
    return {k: frozenset(v) for k, v in out.items()}
