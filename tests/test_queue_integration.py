"""Runs against a real RabbitMQ. Skipped unless RABBITMQ_URL is set: the delay and dead-letter routing live in the
broker, so a mock would prove nothing."""
import json
import os
import time

import pika
import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif("RABBITMQ_URL" not in os.environ, reason="RABBITMQ_URL is not set"),
]


@pytest.fixture
def channel():
    from shared.config import DLQ_NAME, QUEUE_NAME, RETRY_QUEUE_NAME
    from shared.queue import connection_parameters, declare_queues

    connection = pika.BlockingConnection(connection_parameters())
    ch = connection.channel()
    declare_queues(ch)
    for queue in (QUEUE_NAME, RETRY_QUEUE_NAME, DLQ_NAME):
        ch.queue_purge(queue)
    yield ch
    connection.close()


def _get(channel, queue, wait=5.0):
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        method, _, body = channel.basic_get(queue, auto_ack=True)
        if method:
            return json.loads(body)
        time.sleep(0.05)
    return None


def test_delayed_job_returns_to_the_work_queue(channel):
    from shared.config import QUEUE_NAME
    from shared.queue import publish_job

    started = time.monotonic()
    publish_job({"data_id": "a", "values": [1]}, delay_seconds=1)
    assert _get(channel, QUEUE_NAME, wait=0.3) is None
    assert _get(channel, QUEUE_NAME)["data_id"] == "a"
    assert time.monotonic() - started >= 0.9


def test_job_ends_in_the_dead_letter_queue_after_every_attempt(channel):
    from shared.config import DLQ_NAME, MAX_JOB_RETRIES, QUEUE_NAME
    from shared.queue import publish_job
    from worker.worker import handle_job_failure

    publish_job({"data_id": "b", "values": [1], "retry_count": 0})
    for _ in range(MAX_JOB_RETRIES + 1):
        handle_job_failure(_get(channel, QUEUE_NAME, wait=10), RuntimeError("always fails"))
    job = _get(channel, DLQ_NAME)
    assert job["data_id"] == "b" and job["last_error"] == "always fails"
    assert _get(channel, QUEUE_NAME, wait=0.3) is None


def test_readiness_check_reaches_the_broker(channel):
    from shared.queue import check_queue

    check_queue()
