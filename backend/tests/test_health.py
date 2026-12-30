from collections.abc import Generator
from typing import Any

from fastapi.testclient import TestClient

from app.core.enums import ErrorCode
from app.db.session import get_db
from app.main import create_app


class _FakeResult:
    def __init__(self, row: tuple[Any, ...] | None) -> None:
        self._row = row

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._row


class _HealthyFakeSession:
    def execute(self, statement: Any, params: dict[str, Any] | None = None) -> _FakeResult:
        sql = str(statement)
        if "pg_extension" in sql:
            return _FakeResult(("vector",))
        if "system_meta" in sql:
            return _FakeResult(("1",))
        return _FakeResult((1,))


class _MissingVectorFakeSession:
    def execute(self, statement: Any, params: dict[str, Any] | None = None) -> _FakeResult:
        sql = str(statement)
        if "pg_extension" in sql:
            return _FakeResult(None)
        return _FakeResult((1,))


class _BrokenFakeSession:
    def execute(self, statement: Any, params: dict[str, Any] | None = None) -> _FakeResult:
        raise RuntimeError("connection refused")


def test_healthz_returns_ok_and_trace_id() -> None:
    app = create_app()
    client = TestClient(app)

    resp = client.get("/healthz", headers={"X-Trace-ID": "trace-health-001"})
    assert resp.status_code == 200
    assert resp.headers["X-Trace-ID"] == "trace-health-001"
    body = resp.json()
    assert body["status"] == "ok"
    assert body["service"] == "SheFitOps"
    assert "version" in body


def test_readyz_returns_200_when_db_and_pgvector_ready() -> None:
    app = create_app()

    def _override_db() -> Generator[_HealthyFakeSession, None, None]:
        yield _HealthyFakeSession()

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    resp = client.get("/readyz")
    assert resp.status_code == 200
    assert resp.headers.get("X-Trace-ID")
    body = resp.json()
    assert body == {
        "status": "ready",
        "database": "ok",
        "pgvector": "ok",
        "active_rule_version": 1,
    }


def test_readyz_returns_503_when_pgvector_missing() -> None:
    app = create_app()

    def _override_db() -> Generator[_MissingVectorFakeSession, None, None]:
        yield _MissingVectorFakeSession()

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    resp = client.get("/readyz", headers={"X-Trace-ID": "trace-vec-missing"})
    assert resp.status_code == 503
    assert resp.headers["X-Trace-ID"] == "trace-vec-missing"
    body = resp.json()
    assert body["error_code"] == ErrorCode.DB_NOT_READY.value
    assert body["trace_id"] == "trace-vec-missing"
    assert "pgvector" in body["message"]


def test_readyz_returns_503_when_db_unreachable() -> None:
    app = create_app()

    def _override_db() -> Generator[_BrokenFakeSession, None, None]:
        yield _BrokenFakeSession()

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    resp = client.get("/readyz")
    assert resp.status_code == 503
    trace_id = resp.headers.get("X-Trace-ID")
    assert trace_id
    body = resp.json()
    assert body["error_code"] == ErrorCode.DB_NOT_READY.value
    assert body["trace_id"] == trace_id
    assert isinstance(body["message"], str)


def test_not_found_returns_unified_error_envelope() -> None:
    app = create_app()
    client = TestClient(app)

    resp = client.get("/does-not-exist", headers={"X-Trace-ID": "trace-404-test"})
    assert resp.status_code == 404
    assert resp.headers["X-Trace-ID"] == "trace-404-test"
    assert resp.json() == {
        "error_code": ErrorCode.RESOURCE_NOT_FOUND.value,
        "message": "Not Found",
        "trace_id": "trace-404-test",
    }
