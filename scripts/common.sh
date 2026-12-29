# Helpers shared by the check scripts and benchmark.sh. Source it, do not run it.

# Ask Compose for the address, because the port can be changed in .env.
ADDRESS=$(docker compose port api 8000 2>/dev/null) || { echo "FAIL: start it first: docker compose up -d --build"; exit 1; }
API=http://$ADDRESS
TMP=$(mktemp -d)
# Whatever happens, leave the workers running and the temp folder gone.
trap 'rm -rf "$TMP"; docker compose start audio-worker transcribe-worker index-worker 2>/dev/null' EXIT
# On Git Bash, use a C:/... path: Windows curl cannot read /tmp/... in "file=@path".
if command -v cygpath >/dev/null; then TMP=$(cygpath -m "$TMP"); fi

fail() { echo "FAIL: $*"; exit 1; }
in_api() { docker compose exec -T api python -c "$@" | tr -d '\r'; }

# upload FILE TYPE -> prints the lecture id (and remembers it for delete_test_jobs)
upload() {
  curl -sf -F "file=@$1;type=$2" "$API/lectures" | grep -o '"id":"[^"]*"' | cut -d'"' -f4 | tee -a "$TMP/ids"
}
# Remove the jobs this script created, so they do not show up in search results.
delete_test_jobs() {
  in_api 'import sys
from app import db, storage, config
ids = sys.argv[1:]
with db.connection() as conn:
    conn.execute("DELETE FROM lectures WHERE id = ANY(%s::uuid[])", (ids,))
for i in ids:
    for o in storage.client.list_objects(config.MINIO_BUCKET, prefix=f"lectures/{i}/", recursive=True):
        storage.client.remove_object(config.MINIO_BUCKET, o.object_name)
print("test jobs deleted:", len(ids))' $(cat "$TMP/ids")
  : > "$TMP/ids"
}
sql() { docker compose exec -T postgres sh -c 'psql -q -U "$POSTGRES_USER" -d "$POSTGRES_DB" '"${2:-}" <<< "$1" | tr -d '\r'; }
logs() { docker compose logs --no-log-prefix "$1" | grep "$2" || true; }
# Live count from the queue itself.
count() {
  in_api 'import sys
from app import rabbit
with rabbit.connect() as c:
    print(c.channel().queue_declare(sys.argv[1], passive=True).method.message_count)' "$1"
}
send_message() {
  in_api 'import sys, uuid
from app import rabbit
rabbit.publish(sys.argv[1], uuid.UUID(sys.argv[2]))' "$1" "$2"
}
# When the converted audio was written: changes if the work is redone.
audio_written_at() {
  in_api 'import sys
from app import storage, config
from app.audio import audio_key
print(storage.client.stat_object(config.MINIO_BUCKET, audio_key(sys.argv[1])).last_modified)' "$1"
}
job() { curl -sf "$API/lectures/$1"; }
# wait_for ID STAGE STATUS SECONDS: poll the job, printing every change with a timestamp.
wait_for() {
  local start=$SECONDS now="" last=""
  while (( SECONDS - start <= $4 )); do
    now=$(job "$1" | grep -oE '"(stage|status)":"[^"]*"|"(attempts|transcribed_percent)":[0-9]+' | tr '\n' ' ')
    [ "$now" = "$last" ] || echo "  +$(( SECONDS - start ))s  $now"
    last=$now
    [[ $now == *"\"stage\":\"$2\" \"status\":\"$3\""* ]] && return 0
    sleep 0.5
  done
  fail "job $1 did not reach $2/$3 within $4s"
}
wait_for_api() {
  for _ in $(seq 1 60); do curl -sf -m 2 "$API/health" >/dev/null && return; sleep 1; done
  fail "API is not ready (see: docker compose logs api)"
}
# wait_until_empty QUEUE...: wait for older jobs to clear.
wait_until_empty() {
  local queue left
  for _ in $(seq 1 60); do
    left=0; for queue in "$@"; do left=$(( left + $(count "$queue") )); done
    [ "$left" = 0 ] && return
    sleep 1
  done
  fail "older jobs did not finish: $*"
}
