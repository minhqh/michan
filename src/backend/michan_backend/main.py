"""Backend composition for identity, settings and provisioned dashboard catalogs."""
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.openapi.utils import get_openapi
from typing import Any
from sqlalchemy.engine import Engine
from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from starlette.concurrency import run_in_threadpool
from sqlalchemy.exc import DBAPIError
from .common.db import DataIntegrityError, StorageUnavailable
from .commands.recovery import CommandRuntime
from .commands.router import router as command_router
from .commands.schemas import CommandDTO, CommandList, history_parameters
from .dashboard.schemas import LedAlert
from .voice import models as voice_models  # noqa: F401
from .automation import models as automation_models  # noqa: F401
from .alerts import models as alert_models  # noqa: F401
from sqlalchemy import event
from .common.changes import track_models
from .events.hub import EventHub
from .events.router import router as events_router
from .voice.adapter import NLPAdapter
from .voice.router import router as voice_router
from .voice.service import VoiceService
from .common.clock import Clock, SystemClock
from .common.config import Settings
from .common.db import create_database_engine, session_factory
from .common.errors import Problem, install_error_handlers
from .common.abuse_control import AbuseControl
from .identity.router import router as identity_router
from .identity.router import users_router
from .identity.service import IdentityService
from .dashboard.ports import ConnectionObservationPort
from .dashboard.router import router as dashboard_router
from .dashboard.service import DashboardService
from .gateway.adapter import GatewayAdapter
from .gateway.router import router as gateway_router
from .system_settings.gateway_port import GatewayAdapterPort
from .system_settings.router import router as settings_router
from .system_settings.service import SettingsService


class RequestBoundary:
    """Assign HTTP request IDs and suppress already-handled error tracebacks."""
    def __init__(self, app: ASGIApp) -> None:
        """Retain the downstream ASGI application without starting it."""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Forward ASGI messages, re-raising failures only before a response starts."""
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        scope.setdefault("state", {})["request_id"] = str(uuid4())
        started = False

        async def track_send(message: Message) -> None:
            """Remember response initiation before forwarding the message downstream."""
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


def require_abuse_control(request: Request) -> AbuseControl:
    """Return the rate limiter or fail closed if it is unavailable.

    Routes must charge the applicable budgets and
    check permissions before parsing the body.
    """
    controller = request.app.state.abuse_control
    if controller is None:
        raise Problem("ABUSE_CONTROL_UNAVAILABLE")
    return controller


def create_app(
    settings: Settings | None = None,
    *,
    engine: Engine | None = None,
    clock: Clock | None = None,
    gateway_port: GatewayAdapterPort | None = None,
    dashboard_connections: ConnectionObservationPort | None = None,
) -> CORSMiddleware:
    """Compose injectable database resources and the common HTTP error boundary."""
    settings = settings or Settings()
    owns_engine = engine is None
    engine = engine or create_database_engine(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        """Dispose the application-owned engine when the HTTP application stops."""
        api.state.events.start()
        enabled = api.state.gateway.credential is not None
        if enabled:
            try:
                await run_in_threadpool(api.state.commands.recover)
            except (Problem, DataIntegrityError, StorageUnavailable, DBAPIError):
                pass
            await api.state.gateway.start()
        try:
            yield
        finally:
            if enabled:
                await api.state.gateway.close()
            api.state.events.close()
            if owns_engine:
                engine.dispose()

    api = FastAPI(
        title="Mi-chan backend",
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )
    api.state.settings = settings
    api.state.engine = engine
    api.state.sessions = session_factory(engine)
    api.state.clock = clock if clock is not None else SystemClock()
    api.state.events = EventHub(api.state.clock)
    api.state.sessions.configure(info={"publisher": api.state.events})
    event.listen(api.state.sessions, "after_flush", track_models)
    api.state.abuse_control = AbuseControl(api.state.clock)
    api.state.identity = IdentityService(api.state.sessions, api.state.clock, settings)
    api.state.gateway = GatewayAdapter(settings, api.state.clock)
    api.state.settings_service = SettingsService(
        api.state.sessions, api.state.clock, settings, gateway_port if gateway_port is not None else api.state.gateway
    )
    api.state.dashboard = DashboardService(
        api.state.sessions, api.state.clock, settings, dashboard_connections if dashboard_connections is not None else (api.state.gateway if api.state.gateway.credential is not None else None)
    )
    api.state.gateway.bind(api.state.settings_service, api.state.dashboard)
    api.state.commands = CommandRuntime(api.state.sessions, settings, api.state.clock, api.state.gateway)
    api.state.dashboard.commands = api.state.commands
    api.state.gateway.commands = api.state.commands
    api.state.identity.events = api.state.events
    api.state.gateway.publisher = api.state.events
    api.state.voice = VoiceService(api.state.commands, api.state.dashboard, NLPAdapter(settings))
    install_error_handlers(api)
    api.include_router(identity_router)
    api.include_router(users_router)
    api.include_router(settings_router)
    api.include_router(dashboard_router)
    api.include_router(gateway_router)
    api.include_router(command_router)
    api.include_router(events_router)
    api.include_router(voice_router)

    def openapi() -> dict[str, Any]:
        """Document the opaque bearer scheme used by protected auth endpoints."""
        if api.openapi_schema is None:
            schema = get_openapi(title=api.title, version=api.version, routes=api.routes)
            schema["components"]["schemas"]["LedAlert"] = LedAlert.model_json_schema()
            schema["components"]["schemas"]["CommandDTO"] = CommandDTO.model_json_schema()
            command_list = CommandList.model_json_schema(ref_template="#/components/schemas/{model}")
            command_list.pop("$defs", None)
            schema["components"]["schemas"]["CommandList"] = command_list
            schema["paths"]["/api/v1/command-logs"]["get"]["parameters"] = history_parameters()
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
