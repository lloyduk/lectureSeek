"""The message loop shared by all stage workers. A stage only supplies `process(lecture)`."""

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

import pika.exceptions
import psycopg

from app import db, rabbit

MAX_RETRIES = 3  # so a failing file is tried 4 times in total
RECONNECT_SECONDS = 5

log = logging.getLogger("worker")


def keep_consuming(consume: Callable) -> None:
    """Run consume(connection, channel) forever, reconnecting after an outage.

    Closing the connection returns any un-acked message to its queue.
    """
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("pika").setLevel(logging.WARNING)
    while True:
        try:
            # Also proves Postgres is up. Taking messages while it is down would only
            # use up their delivery limit.
            db.init_schema()
            with rabbit.connect() as connection:
                channel = connection.channel()
                rabbit.declare_topology(channel)
                channel.confirm_delivery()
                channel.basic_qos(prefetch_count=1)
                consume(connection, channel)
        except (pika.exceptions.AMQPError, psycopg.OperationalError, OSError) as exc:
            log.error("Connection problem, retrying in %ss: %s: %s",
                      RECONNECT_SECONDS, type(exc).__name__, exc)
        time.sleep(RECONNECT_SECONDS)


def run(stage: str, process: Callable[[dict], None]) -> None:
    def consume(connection, channel):
        log.info("Waiting for %s jobs", stage)
        for method, _, body in channel.consume(stage):
            try:
                lecture_id = rabbit.parse(body)
            except ValueError as exc:
                log.error("%s", exc)
                channel.basic_reject(method.delivery_tag, requeue=False)  # to <stage>.dead
                continue
            handle(connection, channel, stage, process, lecture_id)
            # Last on purpose. If anything above raised, the message is not acked and
            # RabbitMQ delivers it again.
            channel.basic_ack(method.delivery_tag)

    keep_consuming(consume)


def handle(connection, channel, stage: str, process: Callable, lecture_id) -> None:
    """Handle one message. Returning normally means it is safe to ack."""
    position = rabbit.STAGES.index(stage)
    previous_stage = rabbit.STAGES[position - 1] if position > 0 else None
    next_stage = rabbit.STAGES[position + 1]

    action, lecture = db.claim(lecture_id, stage, previous_stage)
    if action == "skip":
        log.info("%s: ignoring duplicate or late %s message", lecture_id, stage)
        return

    if action == "work":
        log.info("%s: %s attempt %s", lecture_id, stage, lecture["attempts"])
        try:
            _run_with_heartbeats(connection, process, lecture)
        except pika.exceptions.AMQPError:
            raise  # we lost the broker, the file is not to blame
        except Exception as exc:
            _retry_or_fail(channel, stage, lecture, exc)
            return
        # 1. Save the result.
        if not db.finish_stage(lecture_id, stage):
            log.info("%s: job changed while we worked on it, dropping our result", lecture_id)
            return
    else:
        log.info("%s: %s already finished, only publishing the next stage", lecture_id, stage)

    # 2. Publish the next stage and wait for the confirm. 3. The caller acks.
    rabbit.send(channel, next_stage, lecture_id)
    db.advance(lecture_id, stage, next_stage)
    log.info("%s: %s done, queued for %s", lecture_id, stage, next_stage)


def _run_with_heartbeats(connection, process: Callable, lecture: dict) -> None:
    """Run process() in a thread while this thread answers RabbitMQ's heartbeats.

    Otherwise RabbitMQ would think the worker died during a long file.
    """
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(process, lecture)
        while not future.done():
            connection.process_data_events(time_limit=0.5)
        future.result()  # re-raises an error from process()


def _retry_or_fail(channel, stage: str, lecture: dict, exc: Exception) -> None:
    lecture_id, attempts = lecture["id"], lecture["attempts"]
    error = (str(exc) or type(exc).__name__).replace("\0", "")[-1000:]
    if attempts > MAX_RETRIES:
        db.fail_stage(lecture_id, stage, f"{stage} failed after {attempts} attempts: {error}")
        log.error("%s: failed for good after %s attempts: %s", lecture_id, attempts, error)
        return
    db.requeue(lecture_id, stage, f"Attempt {attempts} failed, will retry: {error}")
    # Returns only once RabbitMQ has stored the retry. If it raises, the original message
    # stays un-acked, so the job always has at least one message.
    rabbit.send(channel, f"{stage}.retry", lecture_id, delay_seconds=rabbit.RETRY_DELAY_SECONDS)
    log.warning("%s: attempt %s failed, retry in %ss: %s",
                lecture_id, attempts, rabbit.RETRY_DELAY_SECONDS, error)
