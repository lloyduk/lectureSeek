# LectureSeek

LectureSeek turns lecture recordings into searchable text, and plays a recording from the moment
you were looking for.

![Search results for a question about Iceland's electricity, with the player at 10:55](docs/screenshots/search.png)

It runs on one computer with Docker. Transcription and search use small open models on the CPU, so
recordings are not sent to any outside service.

- [How it works](#how-it-works)
- [What happens when something fails](#what-happens-when-something-fails)
- [Measured results](#measured-results)
- [Tradeoffs and limitations](#tradeoffs-and-limitations)
- [Run it](#run-it)
- [Run the tests](#run-the-tests)
- [Credits](#credits)

## How it works

```mermaid
flowchart TD
    browser([Browser]) --> web[web: nginx + React page] --> api[api: FastAPI]
    api -->|audio queue| audio

    subgraph workers [Workers, connected by RabbitMQ queues]
        audio[audio worker:<br/>ffmpeg] -->|transcribe queue| transcribe[transcribe worker:<br/>Whisper]
        transcribe -->|index queue| index[index worker:<br/>bge-small]
    end

    workers -.->|.dead queues| deadletter[dead-letter process:<br/>marks jobs failed]

    api <--> storage
    workers <--> storage
    subgraph storage [Storage]
        minio[(MinIO:<br/>recordings)]
        postgres[(Postgres + pgvector:<br/>jobs, transcripts, chunks)]
    end
    deadletter -.-> postgres
```

What happens to an upload:

1. **Upload.** The API stores the file in MinIO, adds a job to Postgres and puts a message in the
   `audio` queue. It only answers "accepted" once RabbitMQ has confirmed the message.
2. **Audio.** ffmpeg makes a 16 kHz mono file for transcription. For audio uploads it also makes an
   M4A copy for the player, because browsers can only estimate positions in an MP3.
3. **Transcribe.** faster-whisper `small` writes timed text segments. Silence is cut out first,
   because Whisper tends to invent text for it.
4. **Index.** Segments are grouped into chunks of about 30 seconds, and `bge-small-en-v1.5` turns
   each chunk into a vector.
5. **Search.** Semantic search (vectors) and keyword search (Postgres full-text) each return their
   top 20. Reciprocal rank fusion merges them into one list.
6. **Play.** Clicking a result starts the player at that chunk. The media endpoint supports range
   requests, so the browser only fetches the part it needs.

The page shows progress by asking the API for the job list every 1.5 seconds while something is running.

## What happens when something fails

Every worker does the same three things in the same order: **save the result, publish the next
message, then acknowledge its own message.** A crash at any point leaves a message that gets
delivered again. The shared code is in [worker.py](backend/app/worker.py).

| What goes wrong | What happens |
|---|---|
| Worker dies while working | RabbitMQ delivers the message again and the stage starts over. |
| Worker dies after saving, before publishing | The next worker sees the saved result and only publishes. |
| A file causes an error | 3 retries, 10 seconds apart, then the job is marked failed with the reason. |
| A file kills the worker every time | After 4 deliveries the message goes to a `.dead` queue. A separate process marks the job failed. |
| A duplicate or late message arrives | It is ignored if the stage is finished. A job never moves backwards. |
| A job takes far too long | Our own time limit ends it before RabbitMQ's does, because RabbitMQ would requeue it without counting a failure. |
| RabbitMQ restarts during a job | The worker finishes, saves, reconnects and then publishes. |

Results are saved in one transaction with the job's status, so there is never half a transcript.

**Crash test.** The transcribe worker was killed with SIGKILL at 25% of a 90-second clip of real
speech, then started again. The result was compared with an uninterrupted run:

```
transcript while dead: 0 segments
uninterrupted: 26 segments, md5 ffa8c940bcbaa7dccd19a03c8fdf3cc7
after crash:   26 segments, md5 ffa8c940bcbaa7dccd19a03c8fdf3cc7
```

The index worker passes the same kind of test, killed once while embedding and once halfway through
saving: 105 identical chunks.

## Measured results

Measured on one laptop: Intel Core i5-1335U, 15.7 GiB of memory, 7.6 GiB of it available to Docker.
Method and details are in [docs/benchmarks.md](docs/benchmarks.md).

### Transcription

| One real lecture | |
|---|---|
| Audio length | 48 min 12 s |
| Transcription time | 10 min 2 s |
| Peak memory of the worker | 3,345 MiB |

How accurate the transcripts are was not measured.

### Search

How often the right moment came first, or in the top 5. Two lectures, 207 chunks.

| | 7 questions by the project owner | | 20 **AI-written** questions | |
|---|---|---|---|---|
| | **First** | **Top 5** | **First** | **Top 5** |
| Semantic | 3 of 7 | 6 of 7 | **14 of 20** | **19 of 20** |
| Keyword | **6 of 7** | **7 of 7** | 7 of 20 | 12 of 20 |
| Hybrid (used) | 3 of 7 | 6 of 7 | 11 of 20 | 17 of 20 |

**Hybrid did not win either set.** Keyword was best on the owner's questions and semantic was best on
the AI-written ones. Hybrid stayed the default because of a rule set before the second test: switch
to keyword only if it gets more first places than hybrid on the 20 new questions.

Read these numbers with care:

- 27 questions about two lectures are too few to be sure of anything.
- The AI was told to avoid the speaker's words, which favours semantic search.
- Nothing was tuned to the questions.

Typical search time was 26 ms for hybrid, 24 ms for semantic and 1.6 ms for keyword (median, one
search at a time, without HTTP).

## Tradeoffs and limitations

Choices with a cost:

- **A small model on the CPU.** No graphics card needed, but slower and less accurate than larger models.
- **At-least-once delivery.** Messages are not lost, but can arrive twice, so every worker has to
  cope with duplicates.
- **No vector index.** Exact search took 28 ms on 100,000 random vectors. An index would be faster
  but only approximate.
- **Models inside the images.** Nothing is downloaded at startup, but the images are large.

Known limitations:

- **English only** for search. Whisper handles other languages, the search model does not.
- **Always an answer.** Search returns the closest chunks even if nothing is relevant.
- **No login and no delete button.** The ports are only open to your own computer. Keep it that way.
- **A crash starts the stage over.** A transcription killed at 90% begins again at 0%.
- **Short outages only.** If storage is down for longer than the retries take (about 30 seconds),
  jobs fail and have to be uploaded again.
- **Videos play as uploaded**, so some formats, such as MKV, may not play in a browser.
- **Longer recordings** need more memory than the figure above. How much was not measured.
- **Only tested in Chrome**, including at phone size. Not on a real phone, and not in Safari or Firefox.

## Run it

You need:

- [Docker Desktop](https://www.docker.com/products/docker-desktop/), running, with at least 5 GB of
  memory and about 10 GB of free disk space
- [Git](https://git-scm.com/downloads). On Windows, use the **Git Bash** terminal that comes with
  it for all commands below.

**1. Get the code**

```bash
git clone https://github.com/lloyduk/lectureSeek.git
cd lectureSeek
```

**2. Create your settings file**, then open `.env` in a text editor and change the three passwords:

```bash
cp .env.example .env
```

Do this before the first start. Postgres and RabbitMQ keep the password they were first started with.

**3. Start everything.** The first time takes a while, because it downloads the models and builds the images.

```bash
docker compose up -d --build
```

**4. Open <http://localhost:3000>** and upload a recording. When it says "Ready to search", search for
something that was said and click a result.

No recording at hand? This downloads two openly licensed lectures into `samples/`:

```bash
bash scripts/download_samples.sh
```

Other commands:

```bash
docker compose logs -f          # watch what the workers do (Ctrl+C to leave)
docker compose down             # stop, keep your recordings
docker compose down --volumes   # stop and DELETE all recordings and transcripts
```

If a port is taken, or you want a second copy next to the first, use the optional settings at the end
of `.env`.

## Run the tests

The tests run against the real containers, so start everything first. They delete the jobs they
create. Do not upload anything while they run: they stop and kill workers on purpose.

You also need, only for the browser tests, [Node.js](https://nodejs.org/) 24 and Google Chrome.

```bash
bash scripts/download_samples.sh   # once
bash scripts/check_m1.sh           # upload, queue, storage
bash scripts/check_m2.sh           # retries, dead-lettering, duplicates, crash recovery
bash scripts/check_m3.sh           # transcription and its crash test
bash scripts/check_m4.sh           # unit tests, index crash test, search
bash scripts/check_m5.sh           # the web page in Chrome
```

Each takes between half a minute and three minutes, longer on a busy computer. The exception is the first run of `check_m4.sh`: it
loads both sample lectures, which took about 20 minutes of transcription on the laptop above. Run it
before `check_m5.sh`, which needs them. Each script ends with `ALL MILESTONE … CHECKS PASSED`.

To repeat the search comparison, after `check_m4.sh`:

```bash
docker compose run --rm --build evaluate
```

## Credits

The sample lectures are downloaded by a script and are not part of this repository. Transcript
excerpts from them appear in the screenshots.

- **"CEE 360 4/4/11 Lecture"**, University of Washington.
  [Source](https://archive.org/details/Cee3604411Lecture).
  Licence: [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). Converted and automatically transcribed.
- **"ILO centenary lecture"**, Marcel van der Linden, Centre for the Study of Social and Global
  Justice, University of Nottingham, 2019.
  [Source](https://archive.org/details/ilo_centenary_lecture).
  Licence: [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).

Models: [faster-whisper small](https://huggingface.co/Systran/faster-whisper-small) and
[bge-small-en-v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5), both under the MIT licence.
