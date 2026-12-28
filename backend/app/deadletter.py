"""Marks a job failed when its message lands in a .dead queue.

A worker that is killed cannot report its own failure, so this runs as its own process.
"""

import logging
from functools import partial

from app import db, rabbit, worker

log = logging.getLogger("deadletter")


def on_dead_message(channel, method, _properties, body, stage: str) -> None:
    try:
        lecture_id = rabbit.parse(body)
    except ValueError as exc:
        log.error("Dropping dead message: %s", exc)
    else:
        error = (f"{stage} gave up: the worker stopped unexpectedly every time it handled "
                 f"this file ({rabbit.DELIVERY_LIMIT + 1} deliveries).")
        if db.fail_stage(lecture_id, stage, error):
            log.error("%s: marked failed: %s", lecture_id, error)
        else:
            log.info("%s: already failed or past %s, nothing to change", lecture_id, stage)
    # Only after Postgres has committed. If it is down, the message waits in the queue.
    channel.basic_ack(method.delivery_tag)


def consume(_connection, channel) -> None:
    for stage in rabbit.STAGES:
        channel.basic_consume(f"{stage}.dead", partial(on_dead_message, stage=stage))
    log.info("Watching the dead-letter queues")
    channel.start_consuming()


if __name__ == "__main__":
    worker.keep_consuming(consume)
