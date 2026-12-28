"""MinIO (S3-compatible) object storage."""

import logging
import time
from typing import BinaryIO, Iterator

from minio import Minio

from app import config

log = logging.getLogger(__name__)

# Upload in 10 MB parts so a large lecture is never held in memory at once.
PART_SIZE = 10 * 1024 * 1024

client = Minio(
    config.MINIO_ENDPOINT,
    access_key=config.MINIO_ACCESS_KEY,
    secret_key=config.MINIO_SECRET_KEY,
    secure=False,  # plain HTTP inside the Docker network
)


def ensure_bucket(timeout_seconds: int = 60) -> None:
    """Create the bucket if needed, waiting for MinIO to finish starting."""
    deadline = time.monotonic() + timeout_seconds
    while True:
        try:
            if not client.bucket_exists(config.MINIO_BUCKET):
                client.make_bucket(config.MINIO_BUCKET)
            return
        except Exception as exc:  # MinIO not reachable yet
            if time.monotonic() > deadline:
                raise
            log.info("Waiting for MinIO: %s", exc)
            time.sleep(2)


def upload(key: str, data: BinaryIO, content_type: str) -> None:
    # length=-1 means "size unknown": the client streams the data as a multipart upload.
    client.put_object(
        config.MINIO_BUCKET, key, data, length=-1,
        part_size=PART_SIZE, content_type=content_type,
    )


def download(key: str, path: str) -> None:
    client.fget_object(config.MINIO_BUCKET, key, path)


def size(key: str) -> int:
    return client.stat_object(config.MINIO_BUCKET, key).size


def read(key: str, offset: int, length: int) -> Iterator[bytes]:
    """Stream part of a file without loading it into memory."""
    response = client.get_object(config.MINIO_BUCKET, key, offset=offset, length=length)
    try:
        yield from response.stream(256 * 1024)
    finally:  # also when the listener jumps elsewhere and the browser hangs up
        response.close()
        response.release_conn()
