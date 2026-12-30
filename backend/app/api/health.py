import logging

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.enums import ErrorCode
from app.core.errors import AppError
from app.db.session import get_db

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


@router.get("/healthz")
def healthz() -> dict[str, str]:
    settings = get_settings()
    return {
        "status": "ok",
        "service": settings.app_name,
        "version": settings.app_version,
        "env": settings.app_env,
    }


@router.get("/readyz")
def readyz(db: Session = Depends(get_db)) -> dict[str, object]:  # noqa: B008
    try:
        db.execute(text("SELECT 1"))
        ext_row = db.execute(
            text("SELECT extname FROM pg_extension WHERE extname = :ext"),
            {"ext": "vector"},
        ).fetchone()
        if ext_row is None:
            raise AppError(
                error_code=ErrorCode.DB_NOT_READY,
                message="PostgreSQL pgvector extension is not installed",
                status_code=503,
            )

        meta_row = db.execute(
            text("SELECT value_text FROM system_meta WHERE key = :meta_key"),
            {"meta_key": "active_rule_version"},
        ).fetchone()
        if meta_row is None:
            raise AppError(
                error_code=ErrorCode.DB_NOT_READY,
                message="system_meta.active_rule_version is missing",
                status_code=503,
            )

        return {
            "status": "ready",
            "database": "ok",
            "pgvector": "ok",
            "active_rule_version": int(meta_row[0]),
        }
    except AppError:
        raise
    except Exception as exc:
        logger.warning("Readiness check failed: %s", exc)
        raise AppError(
            error_code=ErrorCode.DB_NOT_READY,
            message="Database readiness check failed",
            status_code=503,
        ) from exc
