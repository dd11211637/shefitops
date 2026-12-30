from contextlib import AbstractContextManager

from langgraph.checkpoint.postgres import PostgresSaver
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import get_session_factory


def get_psycopg_conn_string() -> str:
    url = get_settings().database_url
    if url.startswith("postgresql+psycopg://"):
        return "postgresql://" + url[len("postgresql+psycopg://") :]
    return url


def get_checkpointer_context() -> AbstractContextManager[PostgresSaver]:
    return PostgresSaver.from_conn_string(get_psycopg_conn_string())


def init_checkpointer_tables() -> dict[str, object]:
    """Initialize LangGraph PostgresSaver tables and verify they exist."""
    conn_str = get_psycopg_conn_string()
    with PostgresSaver.from_conn_string(conn_str) as saver:
        saver.setup()

    with get_session_factory()() as db:
        rows = db.execute(
            text(
                """
                SELECT tablename
                FROM pg_tables
                WHERE schemaname = 'public'
                  AND tablename IN ('checkpoints', 'checkpoint_blobs', 'checkpoint_writes')
                ORDER BY tablename
                """
            )
        ).scalars().all()
    return {
        "initialized": len(rows) >= 2,
        "tables": list(rows),
    }
