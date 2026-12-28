"""HTTP API."""

import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Response, UploadFile

from app import db, embeddings, rabbit, storage
from app import search as search_engine

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_schema()
    storage.ensure_bucket()
    embeddings.embed_query("warm up")  # load the model now, not during the first search
    yield


app = FastAPI(title="LectureSeek", lifespan=lifespan)


@app.get("/health")
def health():
    return {"status": "ok"}


# Plain `def` (not async): FastAPI runs it in a thread pool, so the blocking
# MinIO, Postgres and RabbitMQ calls do not stall other requests.
@app.post("/lectures", status_code=202)
def create_lecture(file: UploadFile, response: Response):
    content_type = file.content_type or ""
    if not content_type.startswith(("audio/", "video/")):
        raise HTTPException(415, "Upload an audio or video file.")

    lecture_id = uuid.uuid4()
    extension = Path(file.filename or "").suffix.lower()[:10]
    object_key = f"lectures/{lecture_id}/original{extension}"

    # 1. Store the file. If this fails there is no job yet, so nothing to clean up.
    try:
        storage.upload(object_key, file.file, content_type)
    except Exception:
        log.exception("Upload to MinIO failed")
        raise HTTPException(503, "Storage is unavailable, try again later.")

    # 2. Record the job.
    db.create_lecture(lecture_id, file.filename or "upload", content_type,
                      object_key, file.size or 0)

    # 3. Queue the first stage. Only return 202 once RabbitMQ has confirmed the
    #    message, otherwise the job would sit in "queued" forever.
    try:
        rabbit.publish("audio", lecture_id)
    except rabbit.PublishError as exc:
        log.error("Could not enqueue lecture %s: %s", lecture_id, exc)
        db.mark_failed(lecture_id, f"Could not enqueue job: {exc}")
        raise HTTPException(503, {"id": str(lecture_id),
                                  "message": "Queue is unavailable, job marked failed."})

    response.headers["Location"] = f"/lectures/{lecture_id}"
    return {"id": str(lecture_id)}


@app.get("/lectures/{lecture_id}")
def get_lecture(lecture_id: uuid.UUID):
    lecture = db.get_lecture(lecture_id)
    if lecture is None:
        raise HTTPException(404, "Lecture not found.")
    return lecture


@app.get("/search")
def search(
    q: str = Query("", max_length=500),
    lecture: uuid.UUID | None = None,
    limit: int = Query(5, ge=1, le=search_engine.CANDIDATES),
):
    q = q.replace("\0", " ").strip()  # Postgres cannot take a zero byte
    if not q:
        raise HTTPException(400, "Type something to search for, for example /search?q=interest+rates")
    if lecture is not None and db.get_lecture(lecture) is None:
        raise HTTPException(404, "Lecture not found.")
    return {"query": q, "results": search_engine.hybrid(q, lecture, limit)}
