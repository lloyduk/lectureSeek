# Two images from one file: "app" (API, audio worker, dead-letter process) and
# "transcribe" (adds Whisper). docker-compose picks the target and the command.
FROM python:3.12.16-slim-bookworm AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt


FROM base AS transcribe

COPY requirements-transcribe.txt .
RUN pip install --no-cache-dir -r requirements-transcribe.txt

# The model is part of the image, pinned to an exact revision, so containers start
# without a download. It comes before the code: editing code does not fetch it again.
RUN python -c "from huggingface_hub import snapshot_download; snapshot_download( \
    'Systran/faster-whisper-small', revision='536b0662742c02347bc0e980a01041f333bce120', \
    local_dir='/models/small')"
ENV HF_HUB_OFFLINE=1

COPY app ./app
COPY tests ./tests


FROM base AS app

COPY app ./app
COPY tests ./tests
