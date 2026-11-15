"""Backend composition for shared database and HTTP infrastructure."""
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI
from sqlalchemy.engine import Engine
from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .common.clock import Clock, SystemClock
from .common.config import Settings
from .common.db import create_database_engine, session_factory
from .common.errors import install_error_handlers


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


def create_app(
    settings: Settings | None = None,
    *,
    engine: Engine | None = None,
    clock: Clock | None = None,
) -> CORSMiddleware:
    """Compose injectable database resources and the common HTTP error boundary."""
    settings = settings or Settings()
    owns_engine = engine is None
    engine = engine or create_database_engine(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        """Dispose the application-owned engine when the HTTP application stops."""
        try:
            yield
        finally:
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
    install_error_handlers(api)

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
