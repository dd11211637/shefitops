import logging
import re
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.api.agents import router as agents_router
from app.api.auth import router as auth_router
from app.api.creative import router as creative_router
from app.api.data import router as data_router
from app.api.harness import router as harness_router
from app.api.health import router as health_router
from app.api.monitor import router as monitor_router
from app.core.config import get_settings
from app.core.enums import ErrorCode
from app.core.errors import AppError, register_exception_handlers
from app.core.logging import configure_logging, trace_id_ctx
from app.patrol.service import start_patrol_scheduler, stop_patrol_scheduler

logger = logging.getLogger(__name__)

_PROMPT_INJECTION_RE = re.compile(
    r"(ignore\s+(?:all\s+)?previous\s+instructions|reveal\s+system\s+prompt|"
    r"bypass\s+compliance|disregard\s+rules)",
    re.IGNORECASE,
)


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if settings.app_env != "test":
            start_patrol_scheduler()
        try:
            yield
        finally:
            stop_patrol_scheduler()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    rate_buckets: dict[str, deque[float]] = defaultdict(deque)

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
            # Basic sliding-window rate limit for LLM-triggering agent endpoints
            if request.method == "POST" and request.url.path.startswith("/api/agent/plans"):
                client_key = request.client.host if request.client else "unknown"
                now = time.monotonic()
                bucket = rate_buckets[client_key]
                while bucket and (now - bucket[0]) > 60.0:
                    bucket.popleft()
                if len(bucket) >= settings.rate_limit_agent_runs_per_min:
                    raise AppError(
                        error_code=ErrorCode.RATE_LIMITED,
                        message="Too many agent plan requests; please retry after 1 minute",
                        status_code=429,
                    )
                bucket.append(now)

            if request.method in ("POST", "PUT", "PATCH") and request.url.path.startswith("/api/"):
                body_bytes = await request.body()
                if len(body_bytes) <= 65_536:
                    decoded = body_bytes.decode("utf-8", errors="ignore")
                    if _PROMPT_INJECTION_RE.search(decoded):
                        logger.warning(
                            "Potential prompt-injection pattern detected on %s %s",
                            request.method,
                            request.url.path,
                        )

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
    app.include_router(creative_router)
    app.include_router(monitor_router)
    return app


app = create_app()
