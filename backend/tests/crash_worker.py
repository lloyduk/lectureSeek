"""The real audio worker with one fault injected. Used by scripts/check_m2.sh.

  python -m tests.crash_worker during-work      die while processing the file
  python -m tests.crash_worker before-publish   die after saving, before publishing
  python -m tests.crash_worker retry-refused    the broker refuses to store the retry
"""

import os
import signal
import sys

import pika.exceptions

from app import audio, rabbit, worker


def die(*_args, **_kwargs):
    print("crash_worker: SIGKILL", flush=True)
    os.kill(os.getpid(), signal.SIGKILL)  # like the out-of-memory killer: no cleanup


def refuse(*_args, **_kwargs):
    raise pika.exceptions.NackError([])


mode = sys.argv[1]
process = audio.process
if mode == "during-work":
    process = die
elif mode == "before-publish":
    rabbit.send = die
elif mode == "retry-refused":
    rabbit.send = refuse
    worker.time.sleep = die  # stop at the reconnect pause instead of looping
else:
    sys.exit(f"unknown mode {mode}")

worker.run("audio", process)
