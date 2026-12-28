"""RabbitMQ: queue topology and reliable publishing.

Topology, for each stage (audio, transcribe, index):
  <stage>        durable quorum queue the stage's worker consumes from
  <stage>.retry  waiting room for failed jobs: nobody consumes it, and when a message's
                 delay runs out RabbitMQ moves it back to <stage>
  <stage>.dead   messages that hit the delivery limit; app/deadletter.py reads these
                 and marks the job failed

Named rabbit.py (not queue.py) so it does not shadow Python's built-in queue module.
"""

import json
from uuid import UUID

import pika
import pika.exceptions

from app import config

STAGES = ("audio", "transcribe", "index")

# If a worker dies while holding a message, RabbitMQ puts it back in the queue
# and counts a failed delivery. After this many, the message goes to <stage>.dead,
# so one "poison" file cannot crash workers forever.
DELIVERY_LIMIT = 3

RETRY_DELAY_SECONDS = 10


class PublishError(Exception):
    """The broker did not confirm that it stored the message."""


def connect() -> pika.BlockingConnection:
    return pika.BlockingConnection(
        pika.ConnectionParameters(
            host=config.RABBITMQ_HOST,
            credentials=pika.PlainCredentials(config.RABBITMQ_USER, config.RABBITMQ_PASSWORD),
            heartbeat=30,
            blocked_connection_timeout=30,
            connection_attempts=3,
            retry_delay=2,
        )
    )


def _dead_letter_to(queue: str) -> dict:
    return {
        "x-queue-type": "quorum",
        "x-dead-letter-exchange": "",  # default exchange routes by queue name
        "x-dead-letter-routing-key": queue,
        # Do not lose a message while moving it to the other queue.
        # (RabbitMQ requires reject-publish overflow for this strategy.)
        "x-dead-letter-strategy": "at-least-once",
        "x-overflow": "reject-publish",
    }


def declare_topology(channel) -> None:
    """Create all queues. Declaring is idempotent, so every process can call this."""
    for stage in STAGES:
        channel.queue_declare(
            queue=f"{stage}.dead",
            durable=True,
            # -1 = no delivery limit. The default (20) would drop the message for good
            # and leave its job stuck.
            arguments={"x-queue-type": "quorum", "x-delivery-limit": -1},
        )
        channel.queue_declare(
            queue=stage,
            durable=True,
            arguments={**_dead_letter_to(f"{stage}.dead"), "x-delivery-limit": DELIVERY_LIMIT},
        )
        channel.queue_declare(
            queue=f"{stage}.retry",
            durable=True,
            arguments=_dead_letter_to(stage),
        )


def send(channel, queue: str, lecture_id: UUID, delay_seconds: int | None = None) -> None:
    """Publish on a channel in confirm mode; return only once the broker stored the message.

    basic_publish blocks until the broker answers. It raises UnroutableError if no queue
    took the message (mandatory=True) and NackError if the broker refused it.
    """
    channel.basic_publish(
        exchange="",
        routing_key=queue,
        body=json.dumps({"lecture_id": str(lecture_id)}),
        properties=pika.BasicProperties(
            delivery_mode=pika.DeliveryMode.Persistent,
            content_type="application/json",
            expiration=str(delay_seconds * 1000) if delay_seconds else None,
        ),
        mandatory=True,
    )


def parse(body: bytes) -> UUID:
    """Read the lecture id from a message. Raises ValueError if it is malformed."""
    try:
        return UUID(json.loads(body)["lecture_id"])
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"Malformed message: {body[:200]!r}") from exc


def publish(stage: str, lecture_id: UUID) -> None:
    """Publish one job message from a process that has no open connection (the API).

    A new connection per call keeps this simple and thread-safe (pika connections
    must not be shared between threads). Uploads are rare, so the cost is fine.
    """
    try:
        with connect() as connection:
            channel = connection.channel()
            declare_topology(channel)
            channel.confirm_delivery()
            send(channel, stage, lecture_id)
    except (pika.exceptions.AMQPError, OSError) as exc:
        raise PublishError(f"{type(exc).__name__}: {exc}") from exc
