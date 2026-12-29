#!/usr/bin/env bash
# Milestone 5 check: the web page in real Chrome, against the real containers (about 1-2
# minutes). Needs Node.js and Google Chrome on this computer, and both sample lectures in the
# system (check_m4.sh takes care of that). Run from the repo root:
#   docker compose up -d --build && bash scripts/check_m5.sh
set -euo pipefail
source "$(dirname "$0")/common.sh"

echo "== Setup"
wait_for_api
docker compose start audio-worker transcribe-worker index-worker 2>/dev/null
for name in engineering history; do
  [ -n "$(sql "SELECT id FROM lectures WHERE filename = '$name.mp3' AND stage = 'done'" -At)" ] \
    || fail "$name.mp3 is not in the system yet: run scripts/check_m4.sh first"
  [ -f "samples/$name.mp3" ] || fail "run scripts/download_samples.sh first"
done
# The originals as plain sound samples, to compare with what the player plays.
for name in engineering history; do
  docker compose exec -T audio-worker ffmpeg -v error -i pipe:0 -ac 1 -ar 4000 -f f32le pipe:1 \
    < "samples/$name.mp3" > "$TMP/$name.f32" &
done
wait
# A 40-second video with real speech, and a file that is no recording at all.
docker compose exec -T audio-worker sh -c 'cat > /tmp/l.mp3 && ffmpeg -nostdin -v error -y -f lavfi \
  -i color=c=0x1f5c4d:s=320x180:r=5 -ss 600 -t 40 -i /tmp/l.mp3 -t 40 -c:v libx264 -pix_fmt yuv420p -c:a aac \
  -movflags +faststart /tmp/v.mp4 && cat /tmp/v.mp4; rm -f /tmp/l.mp3 /tmp/v.mp4' < samples/history.mp3 > "$TMP/new-lecture.mp4"
yes "this is not audio" | head -c 20000 > "$TMP/broken-file.mp3" || true
ls -l "$TMP"

echo
echo "== Range requests through the web server: compare with the whole file"
ID=$(sql "SELECT id FROM lectures WHERE filename = 'engineering.mp3' AND stage = 'done'" -At)
WEB_URL=http://$(docker compose port web 80)
URL=$WEB_URL/api/lectures/$ID/media
curl -sf -o "$TMP/whole" "$URL"; SIZE=$(wc -c < "$TMP/whole"); echo "whole file: $SIZE bytes"
range() {  # RANGE FIRST_BYTE LENGTH
  curl -s -D "$TMP/head" -o "$TMP/part" -H "Range: bytes=$1" "$URL"
  cmp <(tail -c +$(($2 + 1)) "$TMP/whole" | head -c "$3") "$TMP/part" || fail "wrong bytes for $1"
  echo "bytes=$1 -> $(head -1 "$TMP/head" | tr -d '\r'), $3 bytes, identical"
}
range 0-99 0 100
range 5000000-5999999 5000000 1000000
range -1000 $((SIZE - 1000)) 1000
range $((SIZE - 10))- $((SIZE - 10)) 10
CODE=$(curl -s -o /dev/null -w '%{http_code}' -H "Range: bytes=$SIZE-" "$URL"); echo "beyond the end -> $CODE"
[ "$CODE" = 416 ] || fail "expected 416"

echo
echo "== Browser tests"
cd frontend
[ -d node_modules ] || npm ci --no-fund --no-audit
CODE=0; WEB_URL="$WEB_URL" TEST_FILES="$TMP" npx playwright test "$@" || CODE=$?
cd ..
[ -s "$TMP/ids" ] && delete_test_jobs
[ "$CODE" = 0 ] || fail "browser tests failed"

echo
echo "ALL MILESTONE 5 CHECKS PASSED"
