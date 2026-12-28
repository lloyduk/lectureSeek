#!/usr/bin/env bash
# Milestone 3 check against the real containers and real speech (about 2-3 minutes, most of
# it transcribing the same 90-second clip three times). Run from the repo root:
#   bash scripts/download_sample.sh
#   docker compose up -d --build && bash scripts/check_m3.sh
set -euo pipefail
source "$(dirname "$0")/common.sh"

logs() { docker compose logs --no-log-prefix "$1" | grep "$2" || true; }
sql() { docker compose exec -T postgres sh -c 'psql -q -U "$POSTGRES_USER" -d "$POSTGRES_DB" '"${2:-}" <<< "$1" | tr -d '\r'; }
# One line that identifies a transcript: number of segments, plus a hash of all of them.
transcript() {
  sql "SELECT count(*) || ' segments, md5 ' || md5(coalesce(string_agg(
         concat_ws('|', position, start_seconds, end_seconds, text), '~' ORDER BY position), ''))
       FROM segments WHERE lecture_id = '$1'" -At
}
percent() { job "$1" | grep -oE '"transcribed_percent":[0-9]+' | cut -d: -f2; }
wait_for_progress() {  # ID MINIMUM
  for _ in $(seq 1 240); do
    P=$(percent "$1"); (( P >= $2 )) && return
    sleep 0.25
  done
  fail "no progress on $1"
}

echo "== Setup"
[ -f samples/lecture.mp3 ] || fail "run scripts/download_sample.sh first"
wait_for_api
docker compose start audio-worker transcribe-worker 2>/dev/null
wait_until_empty audio audio.retry transcribe transcribe.retry
docker compose exec -T audio-worker sh -c 'cat > /tmp/l.mp3 && ffmpeg -nostdin -v error -y -ss 600 -t 90 \
  -i /tmp/l.mp3 -c copy /tmp/clip.mp3 && cat /tmp/clip.mp3; rm /tmp/l.mp3' < samples/lecture.mp3 > "$TMP/clip.mp3"
docker compose exec -T audio-worker ffmpeg -nostdin -v error -f lavfi -i anullsrc=r=16000:cl=mono \
  -t 20 -f wav - > "$TMP/silence.wav"
ls -l "$TMP"
echo "RabbitMQ's view of the ack timeouts (ms):"
docker compose exec -T rabbitmq rabbitmqctl -q list_consumers queue_name arguments | grep -E '^(audio|transcribe)\s'

echo
echo "== 1. Uninterrupted run of 90 seconds of real speech (the reference)"
CLEAN=$(upload "$TMP/clip.mp3" audio/mpeg)
wait_for "$CLEAN" transcribe processing 30

echo
echo "== 2. Meanwhile: a job over its time limit gets a clear error and a delayed retry"
docker compose stop audio-worker 2>/dev/null
SILENT=$(upload "$TMP/silence.wav" audio/wav)
CODE=0
docker compose run --rm -T --no-deps audio-worker python -m tests.crash_worker too-slow 2>&1 \
  | grep -v ' Container ' || CODE=${PIPESTATUS[0]}
echo "  worker exit code: $CODE"
job "$SILENT" | tee "$TMP/job"; echo
grep -q '"status":"queued"' "$TMP/job" && grep -q 'took longer than the 0.05 minute limit' "$TMP/job" \
  || fail "expected a queued retry with a clear error"
[ "$CODE" = 1 ] || fail "expected the worker to restart itself"
docker compose start audio-worker 2>/dev/null
# Also queue a job whose audio file has vanished: test 7 looks at how it ends.
BROKEN=$(upload "$TMP/silence.wav" audio/wav)
wait_for "$BROKEN" transcribe queued 30
in_api 'import sys
from app import storage, config
from app.audio import audio_key
storage.client.remove_object(config.MINIO_BUCKET, audio_key(sys.argv[1]))' "$BROKEN"

echo
echo "== Reference run, continued"
wait_for "$CLEAN" index queued 120
logs transcribe-worker "$CLEAN"
REFERENCE=$(transcript "$CLEAN"); echo "$REFERENCE"
[[ $REFERENCE != "0 "* ]] || fail "no segments"
sql "SELECT position, start_seconds AS start, end_seconds AS end, text FROM segments
     WHERE lecture_id = '$CLEAN' ORDER BY position LIMIT 4"

echo "== 3. Silence gives an empty transcript, not made-up text"
wait_for "$SILENT" index queued 60
echo "$(transcript "$SILENT")"
[[ $(transcript "$SILENT") == "0 "* ]] || fail "text was invented for silence"

echo
echo "== 4. Saving is all or nothing, a rerun replaces, a duplicate is ignored"
in_api 'import sys, uuid
from app import db
clean, silent = map(uuid.UUID, sys.argv[1:])
try:
    with db.connection() as conn:
        db.replace_segments(conn, clean, [(0, 1, "new"), (1, 2, None)])  # the 2nd row is invalid
except Exception as exc:
    print("save broken halfway:", type(exc).__name__)
# Give the silent lecture an old transcript, then send it through the stage again.
with db.connection() as conn:
    db.replace_segments(conn, silent, [(0, 1, "old"), (1, 2, "old")])
    conn.execute("UPDATE lectures SET stage = %s, status = %s WHERE id = %s", ("transcribe", "queued", silent))' \
  "$CLEAN" "$SILENT"
[ "$(transcript "$CLEAN")" = "$REFERENCE" ] || fail "a failed save damaged the old transcript"
echo "old transcript intact after the failed save"
echo "rerun: before: $(transcript "$SILENT")"
send_message transcribe "$SILENT"
send_message transcribe "$CLEAN"  # duplicate for a finished stage
wait_for "$SILENT" index queued 60
echo "rerun: after:  $(transcript "$SILENT")"
[[ $(transcript "$SILENT") == "0 "* ]] || fail "old segments were left behind"
for _ in $(seq 1 20); do [ -n "$(logs transcribe-worker "$CLEAN: ignoring")" ] && break; sleep 0.5; done
logs transcribe-worker "$CLEAN: ignoring" | grep . || fail "duplicate was not ignored"
[ "$(transcript "$CLEAN")" = "$REFERENCE" ] || fail "the duplicate changed the transcript"

echo
echo "== 5. CRASH TEST: SIGKILL the worker mid-transcription"
INDEX=$(count index)
CRASHED=$(upload "$TMP/clip.mp3" audio/mpeg)
wait_for_progress "$CRASHED" 20
docker compose kill -s SIGKILL transcribe-worker 2>/dev/null
docker inspect --format 'worker: {{.State.Status}}, exit code {{.State.ExitCode}}' "$(docker compose ps -aq transcribe-worker)" | tee "$TMP/state"
grep -q 'exited, exit code 137' "$TMP/state" || fail "the worker was not killed"
job "$CRASHED" | tee "$TMP/job"; echo
grep -q '"stage":"transcribe","status":"processing"' "$TMP/job" || fail "it was not killed mid-job"
echo "transcript while dead: $(transcript "$CRASHED")"
[[ $(transcript "$CRASHED") == "0 "* ]] || fail "half a transcript was saved"
docker compose start transcribe-worker 2>/dev/null
wait_for "$CRASHED" index queued 120
logs transcribe-worker "$CRASHED"
echo "uninterrupted: $REFERENCE"
echo "after crash:   $(transcript "$CRASHED")"
[ "$(transcript "$CRASHED")" = "$REFERENCE" ] || fail "the transcripts differ"
[ "$(count index)" = $((INDEX + 1)) ] || fail "expected exactly one new index message"
echo "identical, and exactly one index message published"

echo
echo "== 6. RabbitMQ restarts mid-transcription: the work is kept, not redone"
INDEX=$(count index)
OUTAGE=$(upload "$TMP/clip.mp3" audio/mpeg)
wait_for_progress "$OUTAGE" 20
docker compose restart rabbitmq 2>&1
wait_for "$OUTAGE" index queued 120
logs transcribe-worker "$OUTAGE"
[ "$(logs transcribe-worker "$OUTAGE: transcribe attempt" | wc -l)" = 1 ] || fail "the work was redone"
[ "$(transcript "$OUTAGE")" = "$REFERENCE" ] || fail "the transcripts differ"
[ "$(count index)" = $((INDEX + 1)) ] || fail "expected exactly one new index message"
echo "same transcript, transcribed once, exactly one index message"

echo
echo "== 7. A job that cannot be transcribed: 3 delayed retries, then failed"
wait_for "$BROKEN" transcribe failed 60
job "$BROKEN" | tee "$TMP/job"; echo
grep -q '"attempts":4' "$TMP/job" && grep -q 'transcribe failed after 4 attempts' "$TMP/job" || fail "wrong ending"

echo
echo "ALL MILESTONE 3 CHECKS PASSED"
