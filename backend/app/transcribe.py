"""Transcribe stage: turn the prepared audio into timed text with Whisper."""

import logging
import tempfile
import time
from functools import partial
from pathlib import Path

import ctranslate2
import psycopg
from faster_whisper import WhisperModel

from app import db, storage, worker
from app.audio import audio_key

MODEL_DIR = "/models/small"  # baked into the image, see Dockerfile
CPU_THREADS = 4  # measured: 8 or 10 threads are over 3x slower on a laptop CPU, see docs/benchmarks.md
TIME_LIMIT_MINUTES = 120

log = logging.getLogger("transcribe")


def process(model: WhisperModel, lecture: dict):
    lecture_id = lecture["id"]
    started = time.monotonic()
    _report_progress(lecture_id, 0)
    # Whisper picks words at random when it is unsure. A fixed seed makes reruns match.
    ctranslate2.set_random_seed(0)

    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder, "audio.flac")
        storage.download(audio_key(lecture_id), str(source))
        segments, info = model.transcribe(
            str(source),
            vad_filter=True,  # cut out silence, where Whisper tends to invent text
            condition_on_previous_text=False,  # one bad passage must not spoil the next
        )
        result, percent = [], 0
        for segment in segments:  # each step transcribes a bit more audio
            text = segment.text.strip()
            if text:
                result.append((segment.start, segment.end, text))
            # 100 is reserved for "saved".
            now_at = min(99, int(100 * segment.end / info.duration))
            if now_at > percent:
                percent = now_at
                _report_progress(lecture_id, percent)

    log.info("%s: %.1fs of audio (%.1fs speech, language %s) -> %s segments in %.1fs",
             lecture_id, info.duration, info.duration_after_vad, info.language,
             len(result), time.monotonic() - started)
    return partial(db.replace_segments, lecture_id=lecture_id, segments=result)


def _report_progress(lecture_id, percent: int) -> None:
    try:
        db.set_progress(lecture_id, percent)
    except psycopg.OperationalError as exc:  # not worth losing the transcription for
        log.warning("Could not store progress: %s", exc)


if __name__ == "__main__":
    model = WhisperModel(MODEL_DIR, device="cpu", compute_type="int8", cpu_threads=CPU_THREADS)
    worker.run("transcribe", partial(process, model), TIME_LIMIT_MINUTES)
