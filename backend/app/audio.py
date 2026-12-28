"""Audio stage: turn any upload into 16 kHz mono FLAC, ready for transcription."""

import subprocess
import tempfile
from pathlib import Path

from app import storage, worker

FFMPEG_TIMEOUT_SECONDS = 20 * 60
TIME_LIMIT_MINUTES = 25  # ffmpeg plus download and upload


def audio_key(lecture_id) -> str:
    return f"lectures/{lecture_id}/audio.flac"


def process(lecture: dict) -> None:
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder, "input")
        result = Path(folder, "audio.flac")
        storage.download(lecture["object_key"], str(source))
        convert(source, result)
        # Same key every time, so doing this twice overwrites instead of duplicating.
        with result.open("rb") as data:
            storage.upload(audio_key(lecture["id"]), data, "audio/flac")


def convert(source: Path, result: Path) -> None:
    command = [
        "ffmpeg", "-nostdin", "-v", "error",
        "-protocol_whitelist", "file",  # an upload must not make ffmpeg open URLs
        "-i", source.name,
        "-map", "0:a:0", "-ac", "1", "-ar", "16000",  # first audio track only
        result.name,
    ]
    # Relative names, so error messages do not show our temp folder.
    done = subprocess.run(command, cwd=source.parent, capture_output=True,
                          timeout=FFMPEG_TIMEOUT_SECONDS)
    if done.returncode != 0:
        message = done.stderr.decode(errors="replace").strip()[-500:]
        raise RuntimeError(f"ffmpeg could not read the audio: {message}")


if __name__ == "__main__":
    worker.run("audio", process, TIME_LIMIT_MINUTES)
