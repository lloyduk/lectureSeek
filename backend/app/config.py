"""All settings come from environment variables (see .env.example)."""

import os
from urllib.parse import quote


def _require(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


# Escape the credentials: characters such as @ : / have a meaning inside a URL.
DATABASE_URL = (
    f"postgresql://{quote(_require('POSTGRES_USER'), safe='')}"
    f":{quote(_require('POSTGRES_PASSWORD'), safe='')}"
    f"@{os.environ.get('POSTGRES_HOST', 'postgres')}:5432/{_require('POSTGRES_DB')}"
)

RABBITMQ_HOST = os.environ.get("RABBITMQ_HOST", "rabbitmq")
RABBITMQ_USER = _require("RABBITMQ_USER")
RABBITMQ_PASSWORD = _require("RABBITMQ_PASSWORD")

MINIO_ENDPOINT = os.environ.get("MINIO_ENDPOINT", "minio:9000")
MINIO_ACCESS_KEY = _require("MINIO_ROOT_USER")
MINIO_SECRET_KEY = _require("MINIO_ROOT_PASSWORD")
MINIO_BUCKET = os.environ.get("MINIO_BUCKET", "lectures")
