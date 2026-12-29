"""The FastAPI application: mounts every router, starts the background loops and serves the workstation UI.

Must never: skip operator sign-in on a protected route, start LIVE trading, or expose stack traces with secrets.
Dependencies: every *_api router, operator_auth, the md collector and intelligence loops.
Consumers: uvicorn (systemd corei-os-mini-workstation).
"""
from __future__ import annotations

import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Request, Response

from .operator_auth import admin_router, current_user, require_operator, router as operator_router
from .config_api import router as config_router
from .routes_api import router as routes_router
from .bridge_api import enrol_router as bridge_enrol_router, router as bridge_router
from .trading_api import router as trading_router
from .strategy_studio import router as strategy_studio_router
from . import research_campaigns, strategy_scan_runs
from .intel_api import router as intel_router
from .calc_api import router as calc_router
from .strategy_registry import router as strategy_router
from .strategy_lifecycle import router as strategy_lifecycle_router
from .cockpit_api import command as command_router, router as cockpit_router
from .controls_api import router as controls_router
from .evidence import router as evidence_router
from .infra_api import router as infra_router
from .md_api import router as md_router
from .research_api import router as research_router
from .db_admin_api import router as db_admin_router
from .broker_login import oauth_router, router as broker_login_router
from . import config_store
from .access import context as _access_context
from .access.gate import platform_gate as _platform_gate
from .credentials import storage_ready as credential_storage_ready
from .config import get_settings
from .contracts import PaperRunRequest, PaperRunResult
from .persistence import (
    PersistenceNotConfigured,
    PersistenceUnavailable,
    check_database,
    check_schema,
    get_market_data_assessment,
    get_run,
    save_market_data_assessment,
    save_run,
)
from .market_data import (
    MarketDataAssessmentRequest,
    MarketDataAssessmentResult,
    assess_market_data,
)
from .workflow import run_paper_workflow


settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    import asyncio
    import os
    from . import alerts
    from .intel import engine as intel_engine
    tasks = []
    if os.getenv('COREI_ALERTS', 'on') != 'off' and settings.database_url:
        tasks.append(asyncio.create_task(alerts.run_forever(config_store.transaction)))
    if os.getenv('COREI_INTEL', 'on') != 'off' and settings.database_url:
        tasks.append(asyncio.create_task(intel_engine.run_forever()))  # Stage 2 feature store, every minute
    if os.getenv('COREI_EXECUTION', 'on') != 'off' and settings.database_url:
        from .trading import execution
        execution.start()  # Stage 7 dispatcher and broker look-ups, Stage 8 periodic reconciliation
    if settings.database_url:
        tasks.append(asyncio.create_task(strategy_scan_runs.run_forever()))
    if settings.database_url and os.getenv('COREI_RESEARCH', 'on') != 'off':
        tasks.append(asyncio.create_task(research_campaigns.run_forever()))
    if os.getenv('COREI_INTEGRATION_WEBHOOKS', 'on') != 'off' and settings.database_url:
        from .integration import webhooks as int_webhooks
        tasks.append(asyncio.create_task(int_webhooks.run_forever()))
    if os.getenv('COREI_RISK', 'on') != 'off' and settings.database_url:   # 1.28.0 continuous risk monitor (lease: one holder)
        from .riskintel import monitor as risk_monitor
        tasks.append(asyncio.create_task(risk_monitor.run_forever()))
    if os.getenv('COREI_STRATEGY', 'on') != 'off' and settings.database_url:   # 1.30.0 strategy monitor: health, decay (lease: one holder)
        from .stratintel import live as strategy_monitor
        tasks.append(asyncio.create_task(strategy_monitor.run_forever()))
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()


def _release() -> str:
    """The release in VERSION — the one identity shared by the API, the package, the UI and the updater (0.74.0)."""
    from pathlib import Path
    try:
        return (Path(__file__).resolve().parents[3] / 'VERSION').read_text().strip()
    except OSError:
        return 'unknown'


app = FastAPI(
    title="COREI-OS-MINI API",
    version=_release(),
    description="Configuration, market data, intelligence, strategies, risk, order lifecycle, post-trade and integration services. "
                "Order sending is governed by firm-wide execution controls; LIVE is off by default.",
    lifespan=lifespan,
)


app.include_router(operator_router)
# Integration gateway routes first: /api/config/integrations must not be taken by the generic /api/config/{entity} routes.
from .integration import admin as integration_admin, gateway as integration_gateway  # noqa: E402
app.include_router(integration_admin.router)
app.include_router(integration_gateway.router)
app.include_router(admin_router)
# Strategy routes first: config_router's /api/config/{entity} would otherwise claim them.
app.include_router(strategy_router)
app.include_router(strategy_lifecycle_router)   # 1.37.0: archive, restore, delete
app.include_router(cockpit_router)   # 1.39.0: Instrument cockpit, Signal Truth Engine, Combination Brain
app.include_router(command_router)   # 1.39.0: Command view
app.include_router(controls_router)
app.include_router(evidence_router)
app.include_router(infra_router, dependencies=[Depends(_platform_gate(True))])
app.include_router(md_router, dependencies=[Depends(_platform_gate(False))])
app.include_router(research_router)
from .oc_api import router as oc_router  # noqa: E402
app.include_router(oc_router)
app.include_router(calc_router)
app.include_router(db_admin_router, dependencies=[Depends(_platform_gate(True))])
app.include_router(broker_login_router)
app.include_router(oauth_router)
app.include_router(routes_router)
app.include_router(bridge_router, dependencies=[Depends(_platform_gate(False))])
app.include_router(bridge_enrol_router)
app.include_router(intel_router)
from .riskintel_api import router as riskintel_router  # noqa: E402  (1.28.0 risk intelligence)
app.include_router(riskintel_router)
from .stratintel_api import router as stratintel_router  # noqa: E402  (1.30.0 strategy intelligence)
app.include_router(stratintel_router)
from .studio_api import router as studio_router  # noqa: E402  (1.31.0 Strategy Studio)
app.include_router(studio_router)
from .access_api import router as access_router  # noqa: E402  (1.33.0 organisations and access)
app.include_router(access_router)
from .access_manage_api import router as access_manage_router  # noqa: E402  (1.38.0 Access management actions)
app.include_router(access_manage_router)
from .notify_api import router as notify_router   # 1.43.0 (DEC-204): notifications and sign-in security
app.include_router(notify_router)
app.include_router(trading_router)
app.include_router(strategy_studio_router)
app.include_router(strategy_scan_runs.router)
app.include_router(research_campaigns.router)
app.include_router(config_router)
from .manual import router as manual_router  # noqa: E402  (1.44.0)
app.include_router(manual_router)

# Integration gateway (0.65.0): /api/v1/automation for external applications, /api/config/integrations for administrators.
from fastapi import Request as _Request  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from .integration.auth import GatewayError, log_usage, request_id as _int_request_id  # noqa: E402



from .credentials import CredentialStorageUnavailable as _KeyUnavailable, FIX as _KEY_FIX  # noqa: E402


@app.exception_handler(_KeyUnavailable)
async def _credential_key_unavailable(request: _Request, exc: _KeyUnavailable):
    """1.19.1: saved passwords, tokens and broker logins need the credential key; say why it failed and the fix
    (was a bare 500 "Internal Server Error")."""
    # 1.40.0: the fix (server commands and paths) is for the platform team; a customer is told who fixes it.
    platform = getattr(request.state, 'corei_platform', True) is not False
    detail = (f'The server cannot open its credential key ({exc}). {_KEY_FIX}' if platform else
              'Saved broker passwords and tokens cannot be opened on this server right now (the credential key). The platform team fixes it.')
    return JSONResponse({'detail': detail}, status_code=503,
                        headers={'Cache-Control': 'no-store'})


@app.exception_handler(GatewayError)
async def _gateway_error(request: _Request, exc: GatewayError):
    body = {'code': exc.code, 'message': exc.message, 'request_id': _int_request_id(request), **({'detail': exc.detail} if exc.detail else {})}
    return JSONResponse({'error': body}, status_code=exc.status,
                        headers={**exc.headers, 'X-Request-ID': _int_request_id(request), 'Cache-Control': 'no-store', 'X-COREI-Error': exc.code})


@app.middleware('http')
async def _tenant_context(request: _Request, call_next):
    """1.33.0 (DEC-182): every signed-in request acts for one organisation; row-level security reads it."""
    from .operator_auth import COOKIE as _COOKIE
    token = request.cookies.get(_COOKIE, '')
    if not token or not request.url.path.startswith('/api'):
        return await call_next(request)
    from starlette.concurrency import run_in_threadpool
    tenant, accounts = await run_in_threadpool(_access_context.session_scope, token)   # 1.48.0 (AC-01): and the accounts the grants name
    tokens = _access_context.set_tenant(tenant, accounts=accounts)
    try:
        return await call_next(request)
    finally:
        _access_context.reset(tokens)


@app.middleware('http')
async def _integration_usage(request: _Request, call_next):
    if not request.url.path.startswith('/api/v1/automation') or request.url.path.endswith('/openapi.json'):
        return await call_next(request)
    import time as _time
    from starlette.concurrency import run_in_threadpool
    request.state.int_started = _time.monotonic()
    rid = _int_request_id(request)
    response = await call_next(request)
    response.headers['X-Request-ID'] = rid
    response.headers['X-COREI-API-Version'] = integration_gateway.API_VERSION
    response.headers.setdefault('Cache-Control', 'no-store')
    code = response.headers.get('x-corei-error')
    await run_in_threadpool(log_usage, request, response.status_code, int(response.headers.get('content-length') or 0) or None, code)
    return response

@app.get("/health")
def health(response: Response) -> dict[str, str | bool]:
    database_ok = check_database(settings.database_url)
    healthy = database_ok
    if not healthy:
        response.status_code = 503
    return {
        "status": "ok" if healthy else "degraded",
        "database": database_ok,
        "execution_mode": settings.execution_mode,
        "demo_enabled": settings.enable_demo,
        "observed_at": datetime.now(timezone.utc).isoformat(),
    }


@app.middleware('http')
async def _timing(request: _Request, call_next):
    """1.43.3: how long each API request takes (Infrastructure > Health > Responsiveness; slow ones logged). Outermost, so
    it includes the sign-in look-up; streams are left out (they stay open by design)."""
    path = request.url.path
    if not path.startswith('/api') or path.endswith('/stream'):
        return await call_next(request)
    from . import responsiveness
    started = time.perf_counter()
    response = await call_next(request)
    ms = (time.perf_counter() - started) * 1000
    response.headers['Server-Timing'] = f'app;dur={ms:.0f}'
    responsiveness.record(request.method, path, ms, response.status_code)
    return response


@app.post("/api/demo/paper-runs", response_model=PaperRunResult, status_code=201, dependencies=[Depends(require_operator)])
def create_paper_run(payload: PaperRunRequest) -> PaperRunResult:
    if not settings.enable_demo:
        raise HTTPException(status_code=404, detail="Demo workflow is disabled")
    try:
        output = run_paper_workflow(payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        save_run(
            settings.database_url,
            UUID(output.run_id),
            payload.instrument_id,
            payload.strategy.strategy_id,
            payload.model_dump(mode="json"),
            output.model_dump(mode="json"),
        )
    except (PersistenceNotConfigured, PersistenceUnavailable) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return output


@app.post(
    "/api/demo/market-data/assess",
    response_model=MarketDataAssessmentResult,
    dependencies=[Depends(require_operator)],
)
def assess_demo_market_data(
    payload: MarketDataAssessmentRequest,
) -> MarketDataAssessmentResult:
    if not settings.enable_demo:
        raise HTTPException(status_code=404, detail="Demo workflow is disabled")
    assessment_id = uuid4()
    output = assess_market_data(payload, str(assessment_id))
    try:
        save_market_data_assessment(
            settings.database_url,
            assessment_id,
            payload.instrument_id,
            payload.evaluated_at,
            payload.model_dump(mode="json"),
            output.model_dump(mode="json"),
        )
    except (PersistenceNotConfigured, PersistenceUnavailable) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return output


@app.get("/api/market-data/assessments/{assessment_id}", dependencies=[Depends(current_user)])
def read_market_data_assessment(assessment_id: UUID) -> dict[str, object]:
    try:
        row = get_market_data_assessment(settings.database_url, assessment_id)
    except (PersistenceNotConfigured, PersistenceUnavailable) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="Market-data assessment not found")
    row["evaluated_at"] = row["evaluated_at"].isoformat()
    row["created_at"] = row["created_at"].isoformat()
    return row


@app.get("/api/paper-runs/{run_id}", dependencies=[Depends(current_user)])
def read_paper_run(run_id: UUID) -> dict[str, object]:
    try:
        row = get_run(settings.database_url, run_id)
    except (PersistenceNotConfigured, PersistenceUnavailable) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="Paper run not found")
    row["created_at"] = row["created_at"].isoformat()
    return row


def build_identity() -> dict[str, object]:
    """What exactly is running: the release from the repository's VERSION file, the commit (from the environment
    COREI_BUILD_COMMIT when deployed as a package, else from Git), and the newest applied migration. Unknown parts
    say "unknown" — never a guess."""
    import os
    import subprocess
    from pathlib import Path
    root = Path(__file__).resolve().parents[3]
    try:
        release = (root / "VERSION").read_text().strip() or "unknown"
    except OSError:
        release = "unknown"
    commit = os.environ.get("COREI_BUILD_COMMIT", "").strip()
    if not commit:
        try:
            commit = subprocess.run(["git", "-C", str(root), "rev-parse", "--short=12", "HEAD"], capture_output=True, text=True,
                                    timeout=2, check=False).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            commit = ""
    schema = "unknown"
    try:
        with config_store.transaction("read") as db:
            if db.execute("SELECT to_regclass('corei_schema_migrations') AS t").fetchone()["t"]:
                schema = db.execute("SELECT max(name) AS n FROM corei_schema_migrations").fetchone()["n"] or "unknown"
    except Exception:  # noqa: BLE001 - identity must answer even when the database does not
        pass
    return {"release": release, "commit": commit or "unknown", "schema": schema}



@app.get("/api/workstation")
def workstation(response: Response) -> dict[str, object]:
    """Identity and actual capability availability for the workstation shell."""
    config_ready = config_store.schema_ready()
    response.headers["Cache-Control"] = "no-store"
    return {
        "project_id": "corei-os-mini",
        "contract_version": 2,
        **build_identity(),
        "database_connected": check_database(settings.database_url),
        "schema_ready": check_schema(settings.database_url),
        "configuration_ready": config_ready,
        "demo_enabled": settings.enable_demo,
        "capabilities": [
            {"id": "configuration", "label": "Configuration", "available": config_ready,
             "reason": "Providers, connections, accounts, instruments, symbol mappings, credentials, order-sending controls and audit. Requires migration 009."},
            {"id": "users", "label": "Users and roles", "available": config_ready,
             "reason": "Administrator, trading operations, risk approver and observer roles. Assigned observers are scoped to accounts. Requires migrations 010 and 065."},
            {"id": "strategies", "label": "Strategies and deployments", "available": config_ready,
             "reason": "Strategy versions with approval and the deployment matrix. Requires migration 011."},
            {"id": "mt5_routing", "label": "MT5 servers and routing", "available": config_ready,
             "reason": "Broker directory search, servers.dat analysis, latency test and per-account address choice. Requires migration 013."},
            {"id": "credential_storage", "label": "Credential encryption", "available": credential_storage_ready(),
             "reason": "Requires the server key file created by scripts/setup-broker-accounts.sh."},
            {"id": "providers", "label": "Provider connectivity", "available": bool(config_store.DATA_ADAPTERS),
             "reason": "Market data and account reads: " + (", ".join(sorted(config_store.DATA_ADAPTERS)) or "none")
                       + ". Order sending: " + (", ".join(sorted(config_store.ORDER_ADAPTERS)) or "no adapter yet") + "."},
            {"id": "assessment", "label": "Market-data collection", "available": True,
             "reason": "Collection plans, live price stream (MT5), quality scoring, feed switching, journal, Parquet history."},
            {"id": "execution", "label": "Order execution", "available": bool(config_store.ORDER_ADAPTERS),
             "reason": "Order engine with paper and real execution: MT5 through the terminal bridge, Upstox order API; UNKNOWN look-ups by tag."},
            {"id": "portfolio", "label": "Portfolio and reconciliation", "available": True,
             "reason": "Positions from fills, broker book snapshots, reconciliation breaks, TCA, journal and statements."},
        ],
    }


# Never reflect submitted values (which may include credentials) in validation errors.
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.responses import JSONResponse

@app.exception_handler(RequestValidationError)
async def safe_validation(request: Request, exc: RequestValidationError):
    if request.url.path.startswith('/api/v1/automation'):
        # Gateway: the standard error shape; field locations and problems only, never the submitted values.
        from .integration.auth import request_id as _rid
        return JSONResponse(status_code=422, content={'error': {
            'code': 'INVALID_REQUEST', 'message': 'The request does not match the schema.', 'request_id': _rid(request),
            'details': [{'field': '.'.join(str(x) for x in e.get('loc', [])), 'problem': e.get('msg')} for e in exc.errors()][:20]}})
    if request.url.path.startswith(('/api/config', '/api/operator', '/api/admin')):
        return JSONResponse(status_code=422, content={'detail': 'Invalid request body. Send a JSON object with the required fields.'})
    return await request_validation_exception_handler(request, exc)
