"""A real worker with one fault injected. Used by the scripts/check_m*.sh scripts.

  python -m tests.crash_worker during-work      die while processing the file
  python -m tests.crash_worker before-publish   die after saving, before publishing
  python -m tests.crash_worker retry-refused    the broker refuses to store the retry
  python -m tests.crash_worker too-slow         run over a 3-second time limit
  python -m tests.crash_worker index-embedding  index worker: die with half the chunks embedded
  python -m tests.crash_worker index-saving     index worker: die halfway through the save
"""

import os
import signal
import sys
import time

import pika.exceptions

from app import audio, rabbit, worker


def die(*_args, **_kwargs):
    print("crash_worker: SIGKILL", flush=True)
    os.kill(os.getpid(), signal.SIGKILL)  # like the out-of-memory killer: no cleanup


def refuse(*_args, **_kwargs):
    raise pika.exceptions.NackError([])


mode = sys.argv[1]
stage = "audio"
process = audio.process
time_limit = audio.TIME_LIMIT_MINUTES
if mode == "during-work":
    process = die
elif mode == "before-publish":
    rabbit.send = die
elif mode == "retry-refused":
    rabbit.send = refuse
    worker.time.sleep = die  # stop at the reconnect pause instead of looping
elif mode == "too-slow":
    process = lambda lecture: time.sleep(3600)
    time_limit = 3 / 60
elif mode == "index-embedding":
    from app import embeddings, index
    stage, process, time_limit = "index", index.process, index.TIME_LIMIT_MINUTES
    embed = embeddings.embed_chunks

    def embed_half_then_die(texts):
        print(f"crash_worker: embedded {len(embed(texts[:len(texts) // 2]))} of {len(texts)}")
        die()
    embeddings.embed_chunks = embed_half_then_die
elif mode == "index-saving":
    from app import db, index
    stage, process, time_limit = "index", index.process, index.TIME_LIMIT_MINUTES
    replace = db.replace_chunks

    def write_half_then_die(conn, lecture_id, chunks, vectors):
        half = len(chunks) // 2
        replace(conn, lecture_id, chunks[:half], vectors[:half])
        print(f"crash_worker: old chunks deleted, {half} of {len(chunks)} written, not committed")
        die()
    db.replace_chunks = write_half_then_die
else:
    sys.exit(f"unknown mode {mode}")

worker.run(stage, process, time_limit)
