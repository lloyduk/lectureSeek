#!/usr/bin/env bash
# Milestone 2 check against the real containers (about a minute). Run from the repo root:
#   docker compose up -d --build && bash scripts/check_m2.sh
# Crashes are real: tests/crash_worker.py runs the normal worker and SIGKILLs it at a
# chosen moment. The normal audio-worker is stopped meanwhile so it cannot step in.
set -euo pipefail
source "$(dirname "$0")/common.sh"

crash_worker() {
  local code=0
  docker compose run --rm -T --no-deps audio-worker python -m tests.crash_worker "$1" 2>&1 \
    | grep -v ' Container ' || code=${PIPESTATUS[0]}
  echo "  worker exit code: $code"
  [ "$code" = 137 ] || fail "expected the worker to die with SIGKILL (137)"
}

echo "== Setup: wait for the API and for the worker to clear any older jobs"
wait_for_api
docker compose start audio-worker 2>/dev/null
wait_until_empty audio audio.retry
docker compose stop transcribe-worker 2>/dev/null  # so we can count what reaches its queue
docker compose exec -T audio-worker sh -c 'ffmpeg -v error -f lavfi -i testsrc=duration=2 \
  -f lavfi -i sine=duration=2:sample_rate=44100 -ac 2 -shortest /tmp/v.mp4 && cat /tmp/v.mp4' > "$TMP/valid.mp4"
yes "this is not audio" | head -c 20000 > "$TMP/corrupt.mp3" || true
ls -l "$TMP"
TRANSCRIBE=$(count transcribe)

echo
echo "== 1. A job that keeps killing the worker ends as failed"
docker compose stop audio-worker 2>/dev/null
KILLER=$(upload "$TMP/valid.mp4" video/mp4)
for _ in 1 2 3 4; do crash_worker during-work; done
wait_for "$KILLER" audio failed 20
job "$KILLER"; echo
job "$KILLER" | grep -q 'gave up: the worker stopped unexpectedly' || fail "unclear error"
[ "$(count audio)" = 0 ] || fail "the message is still in the audio queue"

echo
echo "== 2. Worker dies after saving, before publishing: the next worker only publishes"
CRASHED=$(upload "$TMP/valid.mp4" video/mp4)
crash_worker before-publish
job "$CRASHED"; echo
job "$CRASHED" | grep -q '"stage":"audio","status":"done"' || fail "the result was not saved"
[ "$(count transcribe)" = "$TRANSCRIBE" ] || fail "transcribe was published too early"
BEFORE_AUDIO=$(audio_written_at "$CRASHED")
docker compose start audio-worker 2>/dev/null
wait_for "$CRASHED" transcribe queued 30
docker compose logs --no-log-prefix audio-worker | grep "$CRASHED"
[ "$(audio_written_at "$CRASHED")" = "$BEFORE_AUDIO" ] || fail "the work was redone"
[ "$(count transcribe)" = $((TRANSCRIBE + 1)) ] || fail "expected exactly one new transcribe message"
echo "audio not redone, exactly one transcribe message published"

TRANSCRIBE=$((TRANSCRIBE + 1))
echo
echo "== 3. Broker refuses to store a retry: the original message is kept"
docker compose stop audio-worker 2>/dev/null
REFUSED=$(upload "$TMP/corrupt.mp3" audio/mpeg)
crash_worker retry-refused
KEPT=$(count audio); echo "audio messages: $KEPT, audio.retry messages: $(count audio.retry)"
[ "$KEPT" = 1 ] || fail "the original message was lost"
docker compose start audio-worker 2>/dev/null
echo "(its remaining retries run during the next tests; test 6 checks how it ends)"

echo
echo "== 4. A valid file reaches the transcribe queue"
CORRUPT=$(upload "$TMP/corrupt.mp3" audio/mpeg); CORRUPT_START=$SECONDS  # used in test 6
VALID=$(upload "$TMP/valid.mp4" video/mp4)
wait_for "$VALID" transcribe queued 20
NOW=$(count transcribe); echo "transcribe messages: $TRANSCRIBE -> $NOW"
[ "$NOW" = $((TRANSCRIBE + 1)) ] || fail "expected exactly one new transcribe message"
FORMAT=$(docker compose exec -T audio-worker python -c '
import subprocess, sys
from app import storage
from app.audio import audio_key
storage.download(audio_key(sys.argv[1]), "/tmp/check.flac")
print(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
      "stream=codec_name,sample_rate,channels:format=duration", "-of", "csv=p=0",
      "/tmp/check.flac"], text=True).replace("\n", " "))' "$VALID" | tr -d '\r')
echo "stored audio: $FORMAT"
[[ $FORMAT == "flac,16000,1 "* ]] || fail "expected 16 kHz mono FLAC"

echo
echo "== 5. A duplicate message for a finished stage changes nothing"
BEFORE_JOB=$(job "$VALID"); BEFORE_AUDIO=$(audio_written_at "$VALID")
send_message audio "$VALID"
for _ in $(seq 1 20); do
  docker compose logs --no-log-prefix audio-worker | grep "$VALID: ignoring" && break
  sleep 0.5
done
docker compose logs audio-worker | grep -q "$VALID: ignoring" || fail "duplicate was not ignored"
[ "$(job "$VALID")" = "$BEFORE_JOB" ] || fail "the duplicate changed the job"
[ "$(audio_written_at "$VALID")" = "$BEFORE_AUDIO" ] || fail "the work was redone"
[ "$(count transcribe)" = $((TRANSCRIBE + 1)) ] || fail "the duplicate queued transcribe again"
echo "job row, stored audio and transcribe queue are unchanged"

echo
echo "== 6. A corrupt file is retried 3 times with a delay, then fails"
wait_for "$CORRUPT" audio failed 60
TOOK=$(( SECONDS - CORRUPT_START ))
docker compose logs --no-log-prefix audio-worker | grep "$CORRUPT" | cut -c1-160
job "$CORRUPT"; echo
job "$CORRUPT" | grep -q '"attempts":4' || fail "expected 4 attempts (1 + 3 retries)"
echo "took ${TOOK}s (three 10s delays)"
(( TOOK >= 29 )) || fail "the retries were not delayed"

echo "the job from test 3 also ran to its end:"
wait_for "$REFUSED" audio failed 30
echo
delete_test_jobs
echo "ALL MILESTONE 2 CHECKS PASSED"
