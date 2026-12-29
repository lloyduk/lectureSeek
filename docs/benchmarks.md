# Benchmarks

Every number here was measured on one laptop on 2026-12-28. Nothing is estimated.

## Transcribing one real lecture

Run with `bash scripts/download_samples.sh && bash scripts/benchmark.sh`.

| | |
|---|---|
| Audio length | 2892.1 s (48 min 12 s), of which 2834.6 s was kept as speech |
| Transcription time | 601.6 s (10 min 2 s): 0.21 s per second of audio |
| Audio stage before it (MP3 to FLAC) | 4.5 s; 23.3 s since it also makes the M4A copy for the player |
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

**Decision: hybrid stays the default.** The rule was set before the run: switch to keyword if it
got more first places than hybrid on 20 new questions. It got fewer (7 against 11).

### 20 AI-written questions (`evaluation/questions_ai.toml`)

Run once, on 2026-12-28, after the questions were committed (`656ae69`).

| | Right moment first | In the top 5 | Median time | 95th percentile |
|---|---|---|---|---|
| Semantic | 14/20 (70%) | 19/20 (95%) | 24.4 ms | 42.7 ms |
| Keyword | 7/20 (35%) | 12/20 (60%) | 1.6 ms | 3.1 ms |
| Hybrid | 11/20 (55%) | 17/20 (85%) | 26.4 ms | 46.6 ms |

### 7 questions by the project owner (`evaluation/questions.toml`)

| | Right moment first | In the top 5 | Median time | 95th percentile |
|---|---|---|---|---|
| Semantic | 3/7 (43%) | 6/7 (86%) | 20.8 ms | 29.9 ms |
| Keyword | 6/7 (86%) | 7/7 (100%) | 1.5 ms | 3.9 ms |
| Hybrid | 3/7 (43%) | 6/7 (86%) | 21.5 ms | 41.1 ms |

### What this does and does not show

- **The two sets disagree.** Keyword is best on the owner's questions, semantic is best on the
  AI-written ones. Hybrid is never the best, and never the worst on its own. It is a compromise.
- **The instructions favour semantic search.** The AI was told to avoid the speaker's words, and
  matching words is all keyword search can do. Real people often do remember the words, as the
  owner's questions show.
- **An AI is not a student.** It read the full transcript just before writing, so its questions
  are more precise than what somebody remembers a week later. It also read the transcript, not
  the audio, so it shares the transcript's mistakes.
- **The set is small.** 20 questions, 2 lectures, 2 speakers. One question is worth 5 points,
  and the gap between hybrid and keyword is 4 questions.
- Expected time ranges were checked for format and position, not by a person listening.
- Nothing (k, chunk size, number of candidates, tie rule) was tuned to either set.

How the questions were kept independent: a first set was thrown away unread, before any search,
because its writer turned out to know the earlier results. The set used here came from a
separate Claude process with no tools, given only the transcripts and the writing instructions.
Asked separately, a process started the same way listed nothing about this project or its search.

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
