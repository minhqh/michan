"""Backend composition: identity, account administration and system settings."""
import logging
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.openapi.utils import get_openapi
from starlette.middleware.cors import CORSMiddleware

from .common.abuse_control import AbuseControl
from .common.clock import Clock, SystemClock
from .common.config import Settings
from .common.db import create_database_engine, session_factory
from .common.errors import Problem, install_error_handlers
from .dashboard.ports import ConnectionObservationPort
from .dashboard.router import router as dashboard_router
from .dashboard.service import DashboardService
from .identity.router import router as identity_router
from .identity.router import users_router
from .identity.service import IdentityService
from .system_settings.gateway_port import GatewayAdapterPort
from .system_settings.router import router as settings_router
from .system_settings.service import SettingsService


class RequestBoundary:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        scope.setdefault("state", {})["request_id"] = str(uuid4())
        started = False

        async def track_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, track_send)
        except Exception:
            # Starlette rethrows handled 500s after sending the safe response.
            # Do not let Uvicorn log a traceback containing request/SQL secrets.
            if not started:
                raise


def require_abuse_control(request: Request):
    """Return the rate limiter or fail closed if it is unavailable.

    Routes must charge the applicable budgets and check permissions before parsing the body.
    """
    controller = request.app.state.abuse_control
    if controller is None:
        raise Problem("ABUSE_CONTROL_UNAVAILABLE")
    return controller


def create_app(settings: Settings | None = None, *, engine=None, clock: Clock | None = None,
               gateway_port: GatewayAdapterPort | None = None,
               dashboard_connections: ConnectionObservationPort | None = None):
    settings = settings if settings is not None else Settings()
    owns_engine = engine is None
    engine = engine if engine is not None else create_database_engine(settings)

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            if owns_engine:
                engine.dispose()

    api = FastAPI(title="Mi-chan backend", lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    api.state.settings = settings
    api.state.engine = engine
    api.state.sessions = session_factory(engine)
    api.state.clock = clock if clock is not None else SystemClock()
    api.state.abuse_control = AbuseControl(api.state.clock)
    api.state.identity = IdentityService(api.state.sessions, api.state.clock, settings)
    api.state.settings_service = SettingsService(api.state.sessions, api.state.clock, settings, gateway_port)
    api.state.dashboard = DashboardService(
        api.state.sessions, api.state.clock, settings, dashboard_connections
    )
    install_error_handlers(api)
    api.include_router(identity_router)
    api.include_router(users_router)
    api.include_router(settings_router)
    api.include_router(dashboard_router)

    def openapi():
        if api.openapi_schema is None:
            schema = get_openapi(title=api.title, version=api.version, routes=api.routes)
            schema.setdefault("components", {}).setdefault("securitySchemes", {})["BearerSession"] = {
                "type": "http", "scheme": "bearer", "description": "Opaque session token",
            }
            api.openapi_schema = schema
        return api.openapi_schema
    api.openapi = openapi
    # Uvicorn access logs include query strings; use safe application events only.
    logging.getLogger("uvicorn.access").disabled = True
    logging.getLogger("michan_backend").setLevel(settings.log_level)
    application = CORSMiddleware(
        RequestBoundary(api), allow_origins=list(settings.cors_origins),
        allow_methods=["GET", "POST", "PATCH"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["Retry-After"], allow_credentials=False,
    )
    application.api = api
    application.state = api.state
    return application
