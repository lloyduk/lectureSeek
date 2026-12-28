#!/usr/bin/env bash
# Milestone 4 check against the real containers and two real lectures. Takes about 2-3 minutes
# once the lectures are in the system; the first run also has to transcribe them (about 10
# minutes each). Run from the repo root:
#   bash scripts/download_samples.sh
#   docker compose up -d --build && bash scripts/check_m4.sh
set -euo pipefail
source "$(dirname "$0")/common.sh"

lecture_id() { sql "SELECT id FROM lectures WHERE filename = '$1' AND stage = 'done'" -At; }
# A new job at the start of the index stage, with a copy of a real transcript.
copy_lecture() {
  sql "WITH new AS (
         INSERT INTO lectures (id, filename, content_type, object_key, size_bytes, stage)
         SELECT gen_random_uuid(), 'copy of ' || filename, content_type, 'none', 0, 'index'
         FROM lectures WHERE id = '$1' RETURNING id),
       copied AS (
         INSERT INTO segments SELECT new.id, position, start_seconds, end_seconds, text
         FROM segments, new WHERE lecture_id = '$1')
       SELECT id FROM new" -At | tee -a "$TMP/ids"
}
# Identifies a lecture's chunks including their vectors.
chunks() {
  sql "SELECT count(*) || ' chunks, md5 ' || md5(coalesce(string_agg(
         concat_ws('|', position, start_seconds, end_seconds, text, embedding), '~' ORDER BY position), ''))
       FROM chunks WHERE lecture_id = '$1'" -At
}
# Nothing missing, nothing twice: all chunks read in order must equal all segments in order.
covers_transcript() {
  [ "$(sql "SELECT (SELECT string_agg(text, ' ' ORDER BY position) FROM chunks WHERE lecture_id = '$1')
          = (SELECT string_agg(text, ' ' ORDER BY position) FROM segments WHERE lecture_id = '$1')" -At)" = t ] \
    || fail "chunks do not add up to the transcript of $1"
}
crash_worker() {
  docker compose run --rm -T --no-deps index-worker python -m tests.crash_worker "$1" > "$TMP/crash" 2>&1 \
    && fail "the worker did not die" || [ $? = 137 ] || { cat "$TMP/crash"; fail "expected SIGKILL (137)"; }
  grep crash_worker "$TMP/crash" | sed 's/^/  /'
}
search() { curl -s -G -w '\nHTTP %{http_code}\n' "$API/search" "${@}"; }

echo "== Setup: both lectures must be in the system"
wait_for_api
docker compose start audio-worker transcribe-worker index-worker 2>/dev/null
for name in engineering history; do
  if [ -z "$(sql "SELECT id FROM lectures WHERE filename = '$name.mp3' AND status <> 'failed'" -At)" ]; then
    [ -f "samples/$name.mp3" ] || fail "run scripts/download_samples.sh first"
    curl -sf -F "file=@samples/$name.mp3;type=audio/mpeg" "$API/lectures"; echo
  fi
done
for name in engineering history; do
  for _ in $(seq 1 360); do [ -n "$(lecture_id "$name.mp3")" ] && break; sleep 5; done
  [ -n "$(lecture_id "$name.mp3")" ] || fail "$name.mp3 did not finish"
done
ENGINEERING=$(lecture_id engineering.mp3); HISTORY=$(lecture_id history.mp3)
for id in "$ENGINEERING" "$HISTORY"; do
  covers_transcript "$id"
  sql "SELECT filename, count(*) AS chunks, round(min(c.end_seconds - c.start_seconds)::numeric, 1) AS shortest,
         round(avg(c.end_seconds - c.start_seconds)::numeric, 1) AS average,
         round(max(c.end_seconds - c.start_seconds)::numeric, 1) AS longest
       FROM chunks c JOIN lectures l ON l.id = c.lecture_id WHERE l.id = '$id' GROUP BY filename"
done

echo "== 1. Unit tests: chunking and rank fusion"
docker compose run --rm -T --no-deps index-worker pytest -q tests 2>&1 | grep -v ' Container '

echo
echo "== 2. A new upload goes through all three workers"
docker compose exec -T audio-worker sh -c 'cat > /tmp/l.mp3 && ffmpeg -nostdin -v error -y -ss 600 -t 40 \
  -i /tmp/l.mp3 -c copy /tmp/clip.mp3 && cat /tmp/clip.mp3; rm /tmp/l.mp3' < samples/history.mp3 > "$TMP/clip.mp3"
NEW=$(upload "$TMP/clip.mp3" audio/mpeg)
wait_for "$NEW" done done 90
covers_transcript "$NEW"; chunks "$NEW"

echo
echo "== 3. Reference: index a copy of the engineering lecture without interruption"
CLEAN=$(copy_lecture "$ENGINEERING"); send_message index "$CLEAN"
wait_for "$CLEAN" done done 60
REFERENCE=$(chunks "$CLEAN"); echo "$REFERENCE"
[[ $REFERENCE != "0 "* ]] || fail "no chunks"

echo
echo "== 4. CRASH TEST: SIGKILL the index worker while embedding, then again halfway through saving"
docker compose stop index-worker 2>/dev/null
CRASHED=$(copy_lecture "$ENGINEERING"); send_message index "$CRASHED"
for moment in index-embedding index-saving; do
  crash_worker $moment
  job "$CRASHED" | grep -oE '"stage":"index","status":"processing","attempts":[0-9]+' || fail "not killed mid-job"
  echo "  chunks visible while dead: $(chunks "$CRASHED")"
  [[ $(chunks "$CRASHED") == "0 "* ]] || fail "a partial result is visible"
done
docker compose start index-worker 2>/dev/null
wait_for "$CRASHED" done done 60
echo "uninterrupted: $REFERENCE"
echo "after crashes: $(chunks "$CRASHED")"
[ "$(chunks "$CRASHED")" = "$REFERENCE" ] || fail "the chunks differ"
covers_transcript "$CRASHED"
echo "identical, and the chunks read in order equal the transcript: nothing missing, nothing twice"

echo
echo "== 5. Killed while re-indexing: the old chunks stay searchable; a duplicate is ignored"
docker compose stop index-worker 2>/dev/null
sql "UPDATE lectures SET stage = 'index', status = 'queued', attempts = 0 WHERE id = '$CRASHED'"
send_message index "$CRASHED"
crash_worker index-saving
[ "$(chunks "$CRASHED")" = "$REFERENCE" ] || fail "the old chunks were damaged"
echo "  old chunks intact while dead"
docker compose start index-worker 2>/dev/null
wait_for "$CRASHED" done done 60
[ "$(chunks "$CRASHED")" = "$REFERENCE" ] || fail "the chunks differ after re-indexing"
send_message index "$CRASHED"
for _ in $(seq 1 20); do [ -n "$(logs index-worker "$CRASHED: ignoring")" ] && break; sleep 0.5; done
logs index-worker "$CRASHED: ignoring" | grep . || fail "duplicate was not ignored"
[ "$(chunks "$CRASHED")" = "$REFERENCE" ] || fail "the duplicate changed the chunks"

echo
echo "== 6. An index job that always kills the worker ends as failed"
docker compose stop index-worker 2>/dev/null
KILLER=$(copy_lecture "$ENGINEERING"); send_message index "$KILLER"
for _ in 1 2 3 4; do crash_worker index-embedding >/dev/null; done
wait_for "$KILLER" index failed 20
job "$KILLER" | grep -oE '"error":"[^"]*"'
docker compose start index-worker 2>/dev/null

echo
delete_test_jobs  # the copies would show up in the search results below

echo
echo "== 7. Hybrid search picks the right lecture"
check_first() {  # QUESTION EXPECTED_FILE
  search --data-urlencode "q=$1" -d limit=3 > "$TMP/out"
  echo "q: $1"
  docker compose exec -T api python -c 'import json, sys
for r in json.loads(sys.stdin.readline())["results"]:
    minutes, seconds = divmod(int(r["start_seconds"]), 60)
    print("   %.4f  %-15s %2d:%02d  %s..." % (r["score"], r["filename"], minutes, seconds, r["text"][:70]))' < "$TMP/out"
  grep -oE '"filename":"[^"]*"' "$TMP/out" | head -1 | grep -q "$2" || fail "expected $2 first"
}
check_first "How do interest rates change the cost of a construction project?" engineering.mp3
check_first "Why was the International Labour Organization founded?" history.mp3
check_first "cheap electricity for aluminium smelters" engineering.mp3
check_first "trade unions and workers' rights after the First World War" history.mp3

echo
echo "== 8. Filter, limit and bad input"
search --data-urlencode "q=International Labour Organization" -d "lecture=$ENGINEERING" -d limit=20 > "$TMP/out"
grep -oE '"filename":"[^"]*"' "$TMP/out" | sort | uniq -c
grep -q history.mp3 "$TMP/out" && fail "the lecture filter leaked"
[ "$(search -d q=money -d limit=2 | grep -oE '"score"' | wc -l)" = 2 ] || fail "limit was ignored"
expect() {  # CODE CURL_ARGUMENTS...
  local want=$1; shift
  search "$@" > "$TMP/out"; echo "$* -> $(tail -1 "$TMP/out")  $(head -1 "$TMP/out" | cut -c1-110)"
  grep -q "HTTP $want" "$TMP/out" || fail "expected HTTP $want"
}
expect 400
expect 400 -d q=
expect 400 --data-urlencode "q=   "
expect 422 -d q=money -d limit=0
expect 422 -d q=money -d limit=21
expect 422 -d q=money -d lecture=nonsense
expect 404 -d q=money -d lecture=00000000-0000-0000-0000-000000000000
# Odd but valid: only stop words (keyword search finds nothing), and characters that mean
# something to Postgres text search or cannot be stored.
expect 200 --data-urlencode "q=what is the"
grep -q '"score"' "$TMP/out" || fail "semantic results should still be returned"
expect 200 --data-urlencode "q=cost & | ! ( ' \\ :* <->"
expect 200 -d "q=money%00cost"

echo
echo "ALL MILESTONE 4 CHECKS PASSED"
