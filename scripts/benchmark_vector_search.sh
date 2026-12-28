#!/usr/bin/env bash
# How long does exact vector search take as the number of chunks grows? Uses random vectors
# in a throwaway table, never the real chunks. Run from the repo root.
set -euo pipefail
source "$(dirname "$0")/common.sh"

sql "SELECT count(*) AS real_chunks, count(DISTINCT lecture_id) AS lectures FROM chunks"
sql "DROP TABLE IF EXISTS bench_vectors;
CREATE UNLOGGED TABLE bench_vectors AS
  SELECT n AS id, (SELECT array_agg(random() - 0.5) FROM generate_series(1, 384) WHERE n > 0)::vector(384) AS embedding
  FROM generate_series(1, 100000) n;
ALTER TABLE bench_vectors ADD PRIMARY KEY (id);
ANALYZE bench_vectors;"
echo "exact top-5 search, 10 runs each (ms):"
for size in 1000 10000 100000; do
  query="EXPLAIN (ANALYZE, TIMING OFF) SELECT id FROM bench_vectors WHERE id <= $size
    ORDER BY embedding <=> (SELECT embedding FROM bench_vectors WHERE id = 7) LIMIT 5;"
  sql "$(for _ in $(seq 11); do echo "$query"; done)" -At | grep 'Execution Time' | tail -10 \
    | grep -oE '[0-9.]+' | sort -n | awk -v n=$size '{t[NR]=$1} END {printf "%7d chunks: median %.1f, slowest %.1f\n", n, (t[5]+t[6])/2, t[10]}'
done
sql "DROP TABLE bench_vectors"
