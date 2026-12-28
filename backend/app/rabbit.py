"""RabbitMQ: queue topology and reliable publishing.

Topology, for each stage (audio, transcribe, index):
  <stage>       durable quorum queue the stage's worker consumes from
  <stage>.dead  dead-letter queue for messages that cannot be processed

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


def declare_topology(channel) -> None:
    """Create all queues. Declaring is idempotent, so every process can call this."""
    for stage in STAGES:
        channel.queue_declare(
            queue=f"{stage}.dead",
            durable=True,
            arguments={"x-queue-type": "quorum"},
        )
        channel.queue_declare(
            queue=stage,
            durable=True,
            arguments={
                "x-queue-type": "quorum",
                "x-delivery-limit": DELIVERY_LIMIT,
                "x-dead-letter-exchange": "",  # default exchange routes by queue name
                "x-dead-letter-routing-key": f"{stage}.dead",
                # Do not lose a message on its way to the dead-letter queue.
                # (RabbitMQ requires reject-publish overflow for this strategy.)
                "x-dead-letter-strategy": "at-least-once",
                "x-overflow": "reject-publish",
            },
        )


def publish(stage: str, lecture_id: UUID) -> None:
    """Publish a persistent job message and wait until the broker confirms it.

    A new connection per call keeps this simple and thread-safe (pika connections
    must not be shared between threads). Uploads are rare, so the cost is fine.
    """
    try:
        with connect() as connection:
            channel = connection.channel()
            declare_topology(channel)
            channel.confirm_delivery()
            # With confirms on, basic_publish blocks until the broker answers. It raises
            # UnroutableError if no queue took the message (mandatory=True) and
            # NackError if the broker refused it.
            channel.basic_publish(
                exchange="",
                routing_key=stage,
                body=json.dumps({"lecture_id": str(lecture_id)}),
                properties=pika.BasicProperties(
                    delivery_mode=pika.DeliveryMode.Persistent,
                    content_type="application/json",
                ),
                mandatory=True,
            )
    except (pika.exceptions.AMQPError, OSError) as exc:
        raise PublishError(f"{type(exc).__name__}: {exc}") from exc
