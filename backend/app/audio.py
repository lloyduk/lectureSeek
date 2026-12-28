"""Audio stage: make the two audio files the rest of the system needs.

  audio.flac    16 kHz mono, for transcription
  playback.m4a  for the player on the web page (not for videos, which play as they are)
"""

import subprocess
import tempfile
from pathlib import Path

from app import storage, worker

FFMPEG_TIMEOUT_SECONDS = 20 * 60
TIME_LIMIT_MINUTES = 25  # ffmpeg plus download and upload


def audio_key(lecture_id) -> str:
    return f"lectures/{lecture_id}/audio.flac"


def playback_key(lecture_id) -> str:
    return f"lectures/{lecture_id}/playback.m4a"


def is_video(lecture: dict) -> bool:
    return lecture["content_type"].startswith("video/")


def process(lecture: dict) -> None:
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        storage.download(lecture["object_key"], str(folder / "input"))
        convert(folder, with_playback=not is_video(lecture))
        # Same keys every time, so doing this twice overwrites instead of duplicating.
        with (folder / "audio.flac").open("rb") as data:
            storage.upload(audio_key(lecture["id"]), data, "audio/flac")
        if not is_video(lecture):
            with (folder / "playback.m4a").open("rb") as data:
                storage.upload(playback_key(lecture["id"]), data, "audio/mp4")


def convert(folder: Path, with_playback: bool) -> None:
    """Read "input" in this folder and write audio.flac, and playback.m4a if asked."""
    command = [
        "ffmpeg", "-nostdin", "-v", "error",
        "-protocol_whitelist", "file",  # an upload must not make ffmpeg open URLs
        "-i", "input",
        "-map", "0:a:0", "-ac", "1", "-ar", "16000", "audio.flac",  # first audio track only
    ]
    if with_playback:
        # Browsers only estimate positions in an MP3 and can be seconds off. M4A has an exact
        # index, and "faststart" puts it at the front so playing can begin at once.
        command += ["-map", "0:a:0", "-c:a", "aac", "-b:a", "96k", "-ar", "44100",
                    "-movflags", "+faststart", "playback.m4a"]
    # Relative names, so error messages do not show our temp folder.
    done = subprocess.run(command, cwd=folder, capture_output=True, timeout=FFMPEG_TIMEOUT_SECONDS)
    if done.returncode != 0:
        message = done.stderr.decode(errors="replace").strip()[-500:]
        raise RuntimeError(f"ffmpeg could not read the audio: {message}")


if __name__ == "__main__":
    worker.run("audio", process, TIME_LIMIT_MINUTES)
