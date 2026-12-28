"""The message loop shared by all stage workers. A stage only supplies `process(lecture)`."""

import logging
import os
import time
from concurrent.futures import Future
from threading import Thread
from typing import Callable

import pika.exceptions
import psycopg

from app import db, rabbit

MAX_RETRIES = 3  # so a failing file is tried 4 times in total
RECONNECT_SECONDS = 5

# RabbitMQ takes a message back if it is not acked in time, and does NOT count that as a
# failed delivery: a job that is always too slow would go round forever. So our own time
# limit has to end the job first. This margin leaves time to record that and ack.
ACK_MARGIN_MINUTES = 5

log = logging.getLogger("worker")


class TimeLimitExceeded(Exception):
    pass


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


def run(stage: str, process: Callable[[dict], Callable | None], time_limit_minutes: float) -> None:
    """Consume a stage's queue forever.

    process(lecture) does the slow work. It may return a function save(conn), which is
    then run in the same transaction that marks the stage done.
    """
    ack_timeout_ms = int((time_limit_minutes + ACK_MARGIN_MINUTES) * 60_000)

    def consume(connection, channel):
        log.info("Waiting for %s jobs (time limit %s min, RabbitMQ ack timeout %s min)",
                 stage, time_limit_minutes, ack_timeout_ms / 60_000)
        messages = channel.consume(stage, arguments={"x-consumer-timeout": ack_timeout_ms})
        for method, _, body in messages:
            try:
                lecture_id = rabbit.parse(body)
            except ValueError as exc:
                log.error("%s", exc)
                channel.basic_reject(method.delivery_tag, requeue=False)  # to <stage>.dead
                continue
            still_running = handle(connection, channel, stage, process, lecture_id,
                                   time_limit_minutes)
            # Last on purpose. If anything above raised, the message is not acked and
            # RabbitMQ delivers it again.
            channel.basic_ack(method.delivery_tag)
            if still_running:
                # A thread cannot be stopped from outside, so end the whole process.
                # Docker starts a fresh one.
                log.error("Restarting to get rid of the job that ran over its time limit")
                connection.close()
                os._exit(1)

    keep_consuming(consume)


def handle(connection, channel, stage: str, process: Callable, lecture_id,
           time_limit_minutes: float) -> bool:
    """Handle one message. Returning normally means it is safe to ack.

    Returns True if process() ran over its time limit and is still running.
    """
    position = rabbit.STAGES.index(stage)
    previous_stage = rabbit.STAGES[position - 1] if position > 0 else None
    is_last = position == len(rabbit.STAGES) - 1

    action, lecture = db.claim(lecture_id, stage, previous_stage)
    if action == "skip":
        log.info("%s: ignoring duplicate or late %s message", lecture_id, stage)
        return False

    if action == "work":
        log.info("%s: %s attempt %s", lecture_id, stage, lecture["attempts"])
        try:
            save = _run_with_heartbeats(connection, process, lecture, time_limit_minutes)
            # 1. Save the result.
            finished = db.finish_stage(lecture_id, stage, save, is_last)
        except psycopg.OperationalError:
            raise  # we lost Postgres, the file is not to blame
        except Exception as exc:
            _retry_or_fail(channel, stage, lecture, exc)
            return isinstance(exc, TimeLimitExceeded)
        if not finished:
            log.info("%s: job changed while we worked on it, dropping our result", lecture_id)
            return False
    else:
        log.info("%s: %s already finished, only publishing the next stage", lecture_id, stage)

    if is_last:
        log.info("%s: %s done, job complete", lecture_id, stage)
        return False

    next_stage = rabbit.STAGES[position + 1]
    # 2. Publish the next stage and wait for the confirm. 3. The caller acks.
    rabbit.send(channel, next_stage, lecture_id)
    db.advance(lecture_id, stage, next_stage)
    log.info("%s: %s done, queued for %s", lecture_id, stage, next_stage)
    return False


def _run_with_heartbeats(connection, process: Callable, lecture: dict, time_limit_minutes: float):
    """Run process() in a thread while this thread answers RabbitMQ's heartbeats.

    Otherwise RabbitMQ would think the worker died during a long file.
    """
    future = Future()

    def work():
        try:
            future.set_result(process(lecture))
        except BaseException as exc:
            future.set_exception(exc)

    deadline = time.monotonic() + time_limit_minutes * 60
    Thread(target=work, daemon=True).start()
    while not future.done():
        if time.monotonic() > deadline:
            raise TimeLimitExceeded(f"took longer than the {time_limit_minutes} minute limit")
        if connection.is_open:
            try:
                connection.process_data_events(time_limit=0.5)
            except pika.exceptions.AMQPError as exc:
                # Finish anyway: the result gets saved, publishing then fails, and the
                # redelivered message only has to publish.
                log.warning("%s: lost RabbitMQ, finishing the work first: %s",
                            lecture["id"], type(exc).__name__)
        else:
            time.sleep(0.5)
    return future.result()  # re-raises an error from process()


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
