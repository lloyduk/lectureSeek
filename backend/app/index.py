"""Index stage: turn a transcript into searchable chunks. This is the last stage."""

import logging
from functools import partial

from app import db, embeddings, worker
from app.chunking import Span, make_chunks

TIME_LIMIT_MINUTES = 10

log = logging.getLogger("index")


def process(lecture: dict):
    segments = [Span(*row) for row in db.get_segments(lecture["id"])]
    chunks = make_chunks(segments)
    vectors = embeddings.embed_chunks([chunk.text for chunk in chunks])
    log.info("%s: %s segments -> %s chunks", lecture["id"], len(segments), len(chunks))
    return partial(db.replace_chunks, lecture_id=lecture["id"], chunks=chunks, vectors=vectors)


if __name__ == "__main__":
    worker.run("index", process, TIME_LIMIT_MINUTES)
