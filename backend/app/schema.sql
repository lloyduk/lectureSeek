-- Applied at startup. Every statement is idempotent so it is safe to run many times.

CREATE TABLE IF NOT EXISTS lectures (
    id           uuid PRIMARY KEY,
    filename     text        NOT NULL,
    content_type text        NOT NULL,
    object_key   text        NOT NULL,
    size_bytes   bigint      NOT NULL,
    -- Which pipeline step the job is on, and how that step is going. The whole job is
    -- finished only at stage 'done'. 'done' at an earlier stage means: result saved,
    -- message for the next stage not confirmed yet.
    stage        text        NOT NULL DEFAULT 'audio'
                 CHECK (stage IN ('audio', 'transcribe', 'index', 'done')),
    status       text        NOT NULL DEFAULT 'queued'
                 CHECK (status IN ('queued', 'processing', 'done', 'failed')),
    -- Times a worker started the current stage (reset when the job moves on).
    attempts     integer     NOT NULL DEFAULT 0,
    error        text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now()
);

-- How much of the audio the transcribe stage has covered.
ALTER TABLE lectures ADD COLUMN IF NOT EXISTS transcribed_percent smallint NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS segments (
    lecture_id    uuid             NOT NULL REFERENCES lectures (id) ON DELETE CASCADE,
    position      integer          NOT NULL,  -- 0, 1, 2, ... in spoken order
    start_seconds double precision NOT NULL,
    end_seconds   double precision NOT NULL,
    text          text             NOT NULL,
    PRIMARY KEY (lecture_id, position)
);

CREATE EXTENSION IF NOT EXISTS vector;

-- What search looks through. No index on embedding: Postgres compares the query with every
-- chunk, which is exact and fast enough (measured in docs/benchmarks.md).
CREATE TABLE IF NOT EXISTS chunks (
    lecture_id    uuid             NOT NULL REFERENCES lectures (id) ON DELETE CASCADE,
    position      integer          NOT NULL,
    start_seconds double precision NOT NULL,
    end_seconds   double precision NOT NULL,
    text          text             NOT NULL,
    embedding     vector(384)      NOT NULL,  -- the size bge-small-en-v1.5 produces
    PRIMARY KEY (lecture_id, position)
);

-- The chunk's words, parsed once when it is saved. Keyword search would otherwise parse every
-- chunk again for each search (75x slower at 10,000 chunks, see docs/benchmarks.md).
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS
    words tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED;
