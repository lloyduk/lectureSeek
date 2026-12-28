#!/usr/bin/env bash
# Runs one long file through the pipeline and prints what was measured. Nothing else heavy
# should be running on the computer. Run from the repo root:
#   bash scripts/download_samples.sh && bash scripts/benchmark.sh [FILE]
set -euo pipefail
source "$(dirname "$0")/common.sh"

wait_for_api
docker compose start audio-worker transcribe-worker 2>/dev/null
wait_until_empty audio audio.retry transcribe transcribe.retry
# Memory peaks are counted since the process started, so start a fresh one.
docker compose restart transcribe-worker 2>/dev/null

cp "${1:-samples/engineering.mp3}" "$TMP/benchmark.mp3"  # its own name, so it is easy to tell apart
ID=$(upload "$TMP/benchmark.mp3" audio/mpeg)
echo "lecture $ID"
LAST=""
while true; do
  NOW=$(job "$ID" | grep -oE '"(stage|status)":"[^"]*"|"(attempts|transcribed_percent)":[0-9]+' | tr '\n' ' ')
  [ "$NOW" = "$LAST" ] || echo "$(date +%T)  $NOW"
  LAST=$NOW
  case $NOW in *'"failed"'*) fail "the job failed" ;; *'"stage":"done"'*) break ;; esac
  sleep 5
done

echo; echo "== Worker logs"
docker compose logs --no-log-prefix audio-worker transcribe-worker index-worker | grep "$ID"
echo; echo "== Measured"
docker compose exec -T transcribe-worker python -c '
import glob, os
for path in glob.glob("/proc/[0-9]*/status"):
    text = open(path).read()
    if path != f"/proc/{os.getpid()}/status" and "Name:\tpython" in text and "app.transcribe" in open(path.replace("status", "cmdline")).read():
        peak = [l for l in text.splitlines() if l.startswith("VmHWM")][0].split()[1]
        print(f"peak memory of the worker process: {int(peak) / 1024:.0f} MiB")
try:
    peak = int(open("/sys/fs/cgroup/memory.peak").read())
    print(f"peak memory of the container (includes file cache): {peak / 1048576:.0f} MiB")
except OSError as exc:
    print("container peak not available:", exc)
cpu = [l.split(":")[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name")]
print(f"CPU: {cpu[0]}, {len(cpu)} logical CPUs visible to Docker")'
docker compose exec -T postgres sh -c 'psql -q -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<< "
  SELECT count(*) AS segments, min(start_seconds) AS first_start, max(end_seconds) AS last_end,
         sum(array_length(regexp_split_to_array(text, '\s+'), 1)) AS words
  FROM segments WHERE lecture_id = '$ID'"
delete_test_jobs
