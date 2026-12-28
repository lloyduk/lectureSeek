"""Postgres access: a small connection pool plus the queries the app needs."""

from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app import config

SCHEMA_FILE = Path(__file__).with_name("schema.sql")

# Opened lazily so importing this module never touches the network.
_pool: ConnectionPool | None = None


@contextmanager
def connection():
    """Borrow a connection. The transaction commits on success, rolls back on error."""
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            config.DATABASE_URL,
            min_size=1,
            max_size=5,
            kwargs={"row_factory": dict_row},
        )
    with _pool.connection() as conn:
        yield conn


def init_schema() -> None:
    # Several containers start at once; the advisory lock stops them from
    # running CREATE TABLE IF NOT EXISTS concurrently (which can still collide).
    with connection() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(1)")
        conn.execute(SCHEMA_FILE.read_text())


def create_lecture(lecture_id: UUID, filename: str, content_type: str,
                   object_key: str, size_bytes: int) -> None:
    with connection() as conn:
        conn.execute(
            """
            INSERT INTO lectures (id, filename, content_type, object_key, size_bytes)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (lecture_id, filename, content_type, object_key, size_bytes),
        )


def get_lecture(lecture_id: UUID) -> dict | None:
    with connection() as conn:
        return conn.execute(
            """
            SELECT id, filename, stage, status, attempts, error, created_at, updated_at
            FROM lectures WHERE id = %s
            """,
            (lecture_id,),
        ).fetchone()


def mark_failed(lecture_id: UUID, error: str) -> None:
    with connection() as conn:
        conn.execute(
            "UPDATE lectures SET status = 'failed', error = %s, updated_at = now() WHERE id = %s",
            (error, lecture_id),
        )
