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

## Search quality: semantic, keyword and hybrid

Run with `docker compose run --rm --build evaluate`. The two sample lectures, 207 chunks.
`GET /search` uses hybrid: the top 20 of semantic and the top 20 of keyword search, combined
with reciprocal rank fusion (k = 60, the standard value).

**Hybrid did not help on the questions measured so far. Keyword search alone is the best.**

Questions 1-7:

| | Right moment first | In the top 5 | Median time | 95th percentile |
|---|---|---|---|---|
| Semantic | 3/7 (43%) | 6/7 (86%) | 21.6 ms | 27.8 ms |
| Keyword | 6/7 (86%) | 7/7 (100%) | 1.9 ms | 3.1 ms |
| Hybrid | 3/7 (43%) | 6/7 (86%) | 23.2 ms | 30.9 ms |

New questions (8 and up): **not measured yet**, they were not in the file.

How to read this:

- Hybrid was added because of questions 1-7, so they cannot judge it fairly. The new questions
  can. Nothing (k, chunk size, the number of candidates, the tie rule) was tuned to any question.
- Seven questions are very few: one question moves a result by 14 percentage points.
- For questions 1 and 3 the right chunk was 2nd in semantic and 1st in keyword, and another
  chunk was the other way round. That is an exact tie. Our rule, chosen before the first run,
  puts the semantic result first. The opposite rule would have given hybrid 5/7, still below
  keyword.
- For question 7 the right chunk was 12th in semantic and 3rd in keyword, which made it 6th.
- Times are for one search at a time inside Python, without HTTP.

## Keyword search: store the parsed words

Postgres first parsed every chunk's text again for each search. Storing the result in a column
gives the same ranking formula the same input. Real chunk texts, repeated to fill the table,
two runs each (one for 207 stored):

| Chunks | Parsed on every search | Stored |
|---|---|---|
| 207 | 10.9 and 10.4 ms | 2.3 ms |
| 10,143 | 302 and 320 ms | 4.3 and 3.9 ms |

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
