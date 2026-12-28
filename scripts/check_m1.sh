#!/usr/bin/env bash
# Milestone 1 check against the real containers. Run from the repo root:
#   docker compose up -d --build && bash scripts/check_m1.sh
set -euo pipefail

source "$(dirname "$0")/common.sh"
json_field() { grep -o "\"$1\":\"[^\"]*\"" | head -1 | cut -d'"' -f4; }

echo "== Pausing the audio worker, so jobs stay in the queue where we can count them"
docker compose stop audio-worker
echo

echo "== Waiting for the API to be ready"
wait_for_api
echo

echo "== Making a 1-second silent WAV inside the api container"
docker compose exec -T api python -c '
import io, sys, wave
buf = io.BytesIO()
with wave.open(buf, "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
    w.writeframes(b"\0\0" * 16000)
sys.stdout.buffer.write(buf.getvalue())' > "$TMP/tone.wav"
ls -l "$TMP/tone.wav"

echo
echo "== 1. Upload: expect 202"
code=$(curl -s -o "$TMP/body" -w '%{http_code}' -F "file=@$TMP/tone.wav;type=audio/wav" "$API/lectures")
cat "$TMP/body"; echo "  -> HTTP $code"
[ "$code" = 202 ] || fail "expected 202"
ID=$(json_field id < "$TMP/body"); echo "$ID" >> "$TMP/ids"

echo
echo "== 2. Job status: expect stage=audio status=queued attempts=0"
curl -s "$API/lectures/$ID" | tee "$TMP/status"; echo
grep -q '"stage":"audio"' "$TMP/status" && grep -q '"status":"queued"' "$TMP/status" \
  && grep -q '"attempts":0' "$TMP/status" || fail "unexpected job status"

echo
echo "== 3. Object is in MinIO"
docker compose exec -T api python -c "
from app import storage, config
s = storage.client.stat_object(config.MINIO_BUCKET, 'lectures/$ID/original.wav')
print(s.object_name, s.size, 'bytes', s.content_type)"

echo
echo "== 4. Message is in the durable quorum queue 'audio'"
docker compose exec -T rabbitmq rabbitmqctl -q list_queues name type durable arguments
BEFORE=$(count audio)
echo "audio messages: $BEFORE"
[ "${BEFORE:-0}" -ge 1 ] || fail "audio queue is empty"

echo
echo "== 5. Wrong file type: expect 415"
echo "hello" > "$TMP/notes.txt"
code=$(curl -s -o "$TMP/body" -w '%{http_code}' -F "file=@$TMP/notes.txt;type=text/plain" "$API/lectures")
cat "$TMP/body"; echo "  -> HTTP $code"
[ "$code" = 415 ] || fail "expected 415"

echo
echo "== 6. Unknown id: expect 404"
code=$(curl -s -o "$TMP/body" -w '%{http_code}' "$API/lectures/00000000-0000-0000-0000-000000000000")
cat "$TMP/body"; echo "  -> HTTP $code"
[ "$code" = 404 ] || fail "expected 404"

echo
echo "== 7. RabbitMQ down: expect 503 and the job marked failed"
docker compose stop rabbitmq
code=$(curl -s -o "$TMP/body" -w '%{http_code}' -F "file=@$TMP/tone.wav;type=audio/wav" "$API/lectures")
cat "$TMP/body"; echo "  -> HTTP $code"
docker compose start rabbitmq
[ "$code" = 503 ] || fail "expected 503"
FAILED_ID=$(json_field id < "$TMP/body"); echo "$FAILED_ID" >> "$TMP/ids"
curl -s "$API/lectures/$FAILED_ID" | tee "$TMP/status"; echo
grep -q '"status":"failed"' "$TMP/status" || fail "job was not marked failed"

echo
echo "== 8. The first job's message survived the RabbitMQ restart"
for _ in $(seq 1 30); do
  AFTER=$(count audio 2>/dev/null) && break
  sleep 2
done
echo "audio messages before restart: $BEFORE, after: ${AFTER:-unknown}"
[ "${AFTER:-}" = "$BEFORE" ] || fail "audio queue lost messages"

echo
delete_test_jobs
echo "ALL MILESTONE 1 CHECKS PASSED"
