import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.enums import ErrorCode
from app.core.logging import trace_id_ctx

logger = logging.getLogger(__name__)


class AppError(Exception):
    def __init__(
        self,
        error_code: ErrorCode | str,
        message: str,
        status_code: int = 400,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.error_code = str(error_code)
        self.message = message
        self.status_code = status_code
        self.details = details


def _error_payload(error_code: str, message: str, trace_id: str) -> dict[str, str]:
    return {
        "error_code": error_code,
        "message": message,
        "trace_id": trace_id,
    }


def _get_trace_id(request: Request) -> str:
    return getattr(request.state, "trace_id", None) or trace_id_ctx.get("-")


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        trace_id = _get_trace_id(request)
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(exc.error_code, exc.message, trace_id),
            headers={"X-Trace-ID": trace_id},
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        trace_id = _get_trace_id(request)
        return JSONResponse(
            status_code=422,
            content=_error_payload(
                ErrorCode.INVALID_REQUEST.value,
                f"Request validation failed: {exc.errors()}",
                trace_id,
            ),
            headers={"X-Trace-ID": trace_id},
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        trace_id = _get_trace_id(request)
        status_map = {
            400: ErrorCode.INVALID_REQUEST.value,
            401: ErrorCode.UNAUTHORIZED.value,
            403: ErrorCode.FORBIDDEN_ROLE.value,
            404: ErrorCode.RESOURCE_NOT_FOUND.value,
            409: ErrorCode.INVALID_STATE_TRANSITION.value,
            429: ErrorCode.RATE_LIMITED.value,
            503: ErrorCode.DB_NOT_READY.value,
        }
        error_code = status_map.get(exc.status_code, ErrorCode.INTERNAL_SERVER_ERROR.value)
        detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(error_code, detail, trace_id),
            headers={"X-Trace-ID": trace_id},
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        trace_id = _get_trace_id(request)
        logger.exception("Unhandled server exception: %s", exc)
        return JSONResponse(
            status_code=500,
            content=_error_payload(
                ErrorCode.INTERNAL_SERVER_ERROR.value,
                "Internal server error",
                trace_id,
            ),
            headers={"X-Trace-ID": trace_id},
        )
