"""Job queue: RabbitMQ locally and on Kubernetes, SQS on AWS.

RabbitMQ topology
  iot-jobs         work queue
  iot-jobs-retry   no consumers; each message waits out its TTL, then RabbitMQ returns it to iot-jobs
  iot-jobs-dlq     jobs that failed every attempt, kept for inspection and replay (scripts/replay_dlq.py)
"""
from __future__ import annotations

import json
import time
import warnings

try:
    import boto3
except ImportError:
    boto3 = None

try:
    import pika
except ImportError:
    pika = None

from shared.config import (
    AWS_REGION,
    DLQ_NAME,
    QUEUE_NAME,
    RABBITMQ_URL,
    RETRY_QUEUE_NAME,
    SQS_DLQ_URL,
    SQS_QUEUE_URL,
    is_local_mode,
)

SQS_MAX_DELAY_SECONDS = 900

# Deprecated for pika 2.0 only; requirements pin 1.x, where it is the supported blocking client
warnings.filterwarnings("ignore", message="BlockingConnection is deprecated")


def connection_parameters() -> pika.URLParameters:
    if pika is None:
        raise RuntimeError("pika is required for queue access")
    params = pika.URLParameters(RABBITMQ_URL)
    params.heartbeat = 30
    params.blocked_connection_timeout = 30
    params.socket_timeout = 5
    return params


def declare_queues(channel) -> None:
    channel.queue_declare(queue=QUEUE_NAME, durable=True)
    channel.queue_declare(
        queue=RETRY_QUEUE_NAME,
        durable=True,
        arguments={"x-dead-letter-exchange": "", "x-dead-letter-routing-key": QUEUE_NAME},
    )
    channel.queue_declare(queue=DLQ_NAME, durable=True)


def check_queue() -> None:
    """Readiness probe: raise if the broker cannot be reached."""
    if not is_local_mode():
        return
    params = connection_parameters()
    params.connection_attempts = 1
    params.socket_timeout = 2
    params.stack_timeout = 3
    pika.BlockingConnection(params).close()


def publish_job(
    job_payload: dict,
    retry_attempts: int = 3,
    retry_backoff_seconds: int = 2,
    delay_seconds: int = 0,
) -> None:
    """Publish a job. delay_seconds holds it back before a worker sees it (used for retries)."""
    if "data_id" not in job_payload:
        raise ValueError("Job payload must include data_id")

    has_legacy_values = "values" in job_payload
    has_node_metrics = "node_id" in job_payload and "metrics" in job_payload
    if not has_legacy_values and not has_node_metrics:
        raise ValueError("Job payload must include values or node metrics")

    if not is_local_mode():
        _send_sqs(SQS_QUEUE_URL, "SQS_QUEUE_URL", job_payload, delay_seconds)
        return

    queue = RETRY_QUEUE_NAME if delay_seconds > 0 else QUEUE_NAME
    _publish_rabbitmq(job_payload, retry_attempts, retry_backoff_seconds, queue, delay_seconds)


def publish_dead_letter(job_payload: dict) -> None:
    """Park a job that failed every attempt."""
    if not is_local_mode():
        _send_sqs(SQS_DLQ_URL, "SQS_DLQ_URL", job_payload, 0)
        return
    _publish_rabbitmq(job_payload, 3, 1, DLQ_NAME, 0)


def _send_sqs(queue_url: str, setting: str, job_payload: dict, delay_seconds: int) -> None:
    if boto3 is None:
        raise RuntimeError("boto3 is required for SQS publishing in cloud mode")
    if not queue_url:
        raise RuntimeError(f"{setting} is required in cloud mode")

    client = boto3.client("sqs", region_name=AWS_REGION)
    client.send_message(
        QueueUrl=queue_url,
        MessageBody=json.dumps(job_payload),
        DelaySeconds=min(int(delay_seconds), SQS_MAX_DELAY_SECONDS),
    )


def _publish_rabbitmq(
    job_payload: dict, retry_attempts: int, retry_backoff_seconds: int, queue: str, delay_seconds: int
) -> None:
    body = json.dumps(job_payload)
    last_error = None

    for attempt in range(1, retry_attempts + 1):
        connection = None
        try:
            connection = pika.BlockingConnection(connection_parameters())
            channel = connection.channel()
            declare_queues(channel)
            channel.confirm_delivery()  # raise instead of losing the job if the broker does not take it
            channel.basic_publish(
                exchange="",
                routing_key=queue,
                body=body,
                properties=pika.BasicProperties(
                    delivery_mode=2,
                    content_type="application/json",
                    expiration=str(int(delay_seconds * 1000)) if delay_seconds > 0 else None,
                ),
                mandatory=True,
            )
            return
        except Exception as exc:
            last_error = exc
            if attempt < retry_attempts:
                time.sleep(retry_backoff_seconds)
        finally:
            if connection and connection.is_open:
                connection.close()

    raise RuntimeError(f"Failed to publish queue job after {retry_attempts} attempts: {last_error}")
