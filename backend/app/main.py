import logging
import time
import uuid

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.api.agents import router as agents_router
from app.api.auth import router as auth_router
from app.api.data import router as data_router
from app.api.harness import router as harness_router
from app.api.health import router as health_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, trace_id_ctx

logger = logging.getLogger(__name__)


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        docs_url="/docs",
        redoc_url="/redoc",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def trace_id_middleware(request: Request, call_next) -> Response:
        incoming = request.headers.get("X-Trace-ID")
        trace_id = incoming.strip() if incoming and incoming.strip() else uuid.uuid4().hex
        request.state.trace_id = trace_id
        token = trace_id_ctx.set(trace_id)
        start = time.perf_counter()
        try:
            response = await call_next(request)
            response.headers["X-Trace-ID"] = trace_id
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            logger.info(
                "%s %s -> %s (%dms)",
                request.method,
                request.url.path,
                response.status_code,
                elapsed_ms,
            )
            return response
        finally:
            trace_id_ctx.reset(token)

    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(data_router)
    app.include_router(harness_router)
    app.include_router(agents_router)
    return app


app = create_app()
