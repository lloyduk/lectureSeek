# Benchmarks

Every number here was measured on one laptop on 2026-12-28. Nothing is estimated.

## Transcribing one real lecture

Run with `bash scripts/download_samples.sh && bash scripts/benchmark.sh`.

| | |
|---|---|
| Audio length | 2892.1 s (48 min 12 s), of which 2834.6 s was kept as speech |
| Transcription time | 601.6 s (10 min 2 s): 0.21 s per second of audio |
| Audio stage before it (MP3 to FLAC) | 4.5 s |
| Peak memory, worker process | 3345 MiB (resident) |
| Peak memory, whole container | 3284 MiB (cgroup) |
| Result | 885 segments, 7774 words, language detected: English |
| CPU | 13th Gen Intel Core i5-1335U (10 cores, 12 threads), on mains power |
| Memory | 15.7 GiB in the laptop, 7.6 GiB available to Docker Desktop |
| Model | faster-whisper `small`, int8, 4 CPU threads, voice activity detection on |

The two memory peaks are counted differently by Linux, so they do not match exactly.
Accuracy was not measured: there is no reference transcript for this recording.

Audio: "CEE 360 4/4/11 Lecture", University of Washington,
<https://archive.org/details/Cee3604411Lecture>,
licensed under [CC BY 3.0](http://creativecommons.org/licenses/by/3.0/).

## Number of CPU threads

The same 120 seconds of that lecture, run one after the other in this order:

| Threads | Time |
|---|---|
| 4 | 35.2 s |
| 8 | 122.5 s |
| 10 | 136.7 s |
| 4 (again) | 31.7 s |

## Search

207 real chunks from the two sample lectures (105 and 102). Two example questions, each
asked 20 times, one at a time (`docker compose run --rm --build evaluate`):

| | Median | 95th percentile |
|---|---|---|
| Our search: whole HTTP request, including embedding the question | 27.3 ms | 39.2 ms |
| Postgres keyword search: database query only | 22.7 ms | 31.1 ms |

Two questions are far too few to judge which search finds better results.

## Does vector search need an index?

Exact top-5 search over random vectors of the same size (384 numbers), 10 runs each
(`bash scripts/benchmark_vector_search.sh`):

| Chunks | Median | Slowest |
|---|---|---|
| 1,000 | 1.0 ms | 5.3 ms |
| 10,000 | 4.6 ms | 6.5 ms |
| 100,000 | 27.6 ms | 30.1 ms |

So there is no index: we have 207 chunks, and an approximate index would give up exact
results to save time nobody would notice. Measure again if the table passes 100,000.
