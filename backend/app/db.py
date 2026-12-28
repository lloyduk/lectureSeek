"""Postgres access: a small connection pool plus the queries the app needs."""

from contextlib import contextmanager
from pathlib import Path
from typing import Callable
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
            SELECT id, filename, stage, status, attempts, transcribed_percent, error,
                   created_at, updated_at
            FROM lectures WHERE id = %s
            """,
            (lecture_id,),
        ).fetchone()


def list_lectures(limit: int = 100) -> list[dict]:
    """The newest lectures first."""
    with connection() as conn:
        return conn.execute(
            """
            SELECT id, filename, content_type, stage, status, attempts, transcribed_percent, error,
                   created_at, updated_at
            FROM lectures ORDER BY created_at DESC LIMIT %s
            """,
            (limit,),
        ).fetchall()


def get_lecture_file(lecture_id: UUID) -> dict | None:
    with connection() as conn:
        return conn.execute(
            "SELECT object_key, content_type FROM lectures WHERE id = %s", (lecture_id,)
        ).fetchone()


def mark_failed(lecture_id: UUID, error: str) -> None:
    with connection() as conn:
        conn.execute(
            "UPDATE lectures SET status = 'failed', error = %s, updated_at = now() WHERE id = %s",
            (error, lecture_id),
        )


# The functions below are used by the workers. Messages can arrive twice or late, so
# every UPDATE names the state it expects and changes nothing if the job has moved on.

def claim(lecture_id: UUID, stage: str, previous_stage: str | None) -> tuple[str, dict | None]:
    """Decide what a message for `stage` means for this job.

    "work"    - do the stage (the job is now "processing")
    "publish" - the result is already saved, only the next stage's message is missing
    "skip"    - finished, failed or unknown job: nothing to do
    """
    with connection() as conn:
        lecture = conn.execute(
            "SELECT * FROM lectures WHERE id = %s FOR UPDATE", (lecture_id,)
        ).fetchone()
        if lecture is None:
            return "skip", None

        state = (lecture["stage"], lecture["status"])
        if state == (stage, "done"):
            return "publish", lecture
        # The previous worker publishes our message just before it advances the row,
        # so we may get here first. In that case we advance the row ourselves.
        if state not in ((stage, "queued"), (stage, "processing"), (previous_stage, "done")):
            return "skip", lecture

        attempts = lecture["attempts"] + 1 if lecture["stage"] == stage else 1
        lecture = conn.execute(
            """
            UPDATE lectures
            SET stage = %s, status = 'processing', attempts = %s, updated_at = now()
            WHERE id = %s RETURNING *
            """,
            (stage, attempts, lecture_id),
        ).fetchone()
        return "work", lecture


def _update_if(lecture_id: UUID, stage: str, status: str, changes: str, params: tuple = ()) -> bool:
    """Apply `changes` only if the job is still at this stage and status."""
    with connection() as conn:
        cursor = conn.execute(
            f"UPDATE lectures SET {changes}, updated_at = now() "
            "WHERE id = %s AND stage = %s AND status = %s",
            (*params, lecture_id, stage, status),
        )
        return cursor.rowcount == 1


def finish_stage(lecture_id: UUID, stage: str, save: Callable | None, is_last: bool) -> bool:
    """Mark the stage done (or the whole job, after the last stage) and store its result
    (`save(conn)`) in the same transaction.

    Either both happen or neither. The UPDATE comes first and locks the row, so if the job
    has moved on, `save` never runs and a late duplicate cannot overwrite the result.
    """
    with connection() as conn:
        cursor = conn.execute(
            """
            UPDATE lectures SET stage = %s, status = 'done', error = NULL, updated_at = now()
            WHERE id = %s AND stage = %s AND status = 'processing'
            """,
            ("done" if is_last else stage, lecture_id, stage),
        )
        if cursor.rowcount == 0:
            return False
        if save is not None:
            save(conn)
        return True


def advance(lecture_id: UUID, stage: str, next_stage: str) -> bool:
    return _update_if(lecture_id, stage, "done",
                      "stage = %s, status = 'queued', attempts = 0", (next_stage,))


def requeue(lecture_id: UUID, stage: str, error: str) -> bool:
    return _update_if(lecture_id, stage, "processing", "status = 'queued', error = %s", (error,))


def fail_stage(lecture_id: UUID, stage: str, error: str) -> bool:
    """Fail the job, unless it already failed or has moved past this stage."""
    with connection() as conn:
        cursor = conn.execute(
            """
            UPDATE lectures SET status = 'failed', error = %s, updated_at = now()
            WHERE id = %s AND stage = %s AND status <> 'failed'
            """,
            (error, lecture_id, stage),
        )
        return cursor.rowcount == 1


def set_progress(lecture_id: UUID, percent: int) -> None:
    _update_if(lecture_id, "transcribe", "processing", "transcribed_percent = %s", (percent,))


def replace_segments(conn, lecture_id: UUID, segments: list[tuple[float, float, str]]) -> None:
    """Swap in a new transcript. Runs inside finish_stage's transaction."""
    conn.execute("DELETE FROM segments WHERE lecture_id = %s", (lecture_id,))
    with conn.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO segments (lecture_id, position, start_seconds, end_seconds, text)
            VALUES (%s, %s, %s, %s, %s)
            """,
            [(lecture_id, position, *segment) for position, segment in enumerate(segments)],
        )
    conn.execute("UPDATE lectures SET transcribed_percent = 100 WHERE id = %s", (lecture_id,))


def get_segments(lecture_id: UUID) -> list[tuple[float, float, str]]:
    with connection() as conn:
        rows = conn.execute(
            "SELECT start_seconds, end_seconds, text FROM segments WHERE lecture_id = %s "
            "ORDER BY position", (lecture_id,)
        ).fetchall()
    return [(row["start_seconds"], row["end_seconds"], row["text"]) for row in rows]


def replace_chunks(conn, lecture_id: UUID, chunks: list, vectors: list[str]) -> None:
    """Swap in new chunks. Runs inside finish_stage's transaction."""
    conn.execute("DELETE FROM chunks WHERE lecture_id = %s", (lecture_id,))
    with conn.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO chunks (lecture_id, position, start_seconds, end_seconds, text, embedding)
            VALUES (%s, %s, %s, %s, %s, %s::vector)
            """,
            [(lecture_id, position, *chunk, vector)
             for position, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True))],
        )


def search_by_meaning(query_vector: str, lecture_id: UUID | None, limit: int) -> list[dict]:
    """The chunks closest in meaning. Score is cosine similarity: 1 is the most."""
    with connection() as conn:
        return conn.execute(
            """
            SELECT c.lecture_id, c.position, l.filename, l.content_type,
                   c.start_seconds, c.end_seconds, c.text,
                   1 - (c.embedding <=> %(vector)s::vector) AS score
            FROM chunks c JOIN lectures l ON l.id = c.lecture_id
            WHERE %(lecture)s::uuid IS NULL OR c.lecture_id = %(lecture)s::uuid
            ORDER BY c.embedding <=> %(vector)s::vector
            LIMIT %(limit)s
            """,
            {"vector": query_vector, "lecture": lecture_id, "limit": limit},
        ).fetchall()


def search_by_words(query: str, lecture_id: UUID | None, limit: int) -> list[dict]:
    """Postgres full-text search with its normal English settings.

    The words are joined with OR. The default, AND, needs one chunk to contain every word of
    the question, which almost never happens.
    """
    with connection() as conn:
        return conn.execute(
            """
            WITH query AS (
                SELECT replace(plainto_tsquery('english', %(query)s)::text, '&', '|')::tsquery AS words
            )
            SELECT c.lecture_id, c.position, l.filename, l.content_type,
                   c.start_seconds, c.end_seconds, c.text,
                   ts_rank(c.words, query.words) AS score
            FROM chunks c JOIN lectures l ON l.id = c.lecture_id, query
            WHERE c.words @@ query.words
              AND (%(lecture)s::uuid IS NULL OR c.lecture_id = %(lecture)s::uuid)
            ORDER BY score DESC, l.filename, c.position
            LIMIT %(limit)s
            """,
            {"query": query, "lecture": lecture_id, "limit": limit},
        ).fetchall()
