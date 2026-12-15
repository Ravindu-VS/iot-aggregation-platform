"""Move jobs from the dead-letter queue back to the work queue, after the cause is fixed.

    docker compose exec worker python scripts/replay_dlq.py --dry-run
    docker compose exec worker python scripts/replay_dlq.py
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pika  # noqa: E402

from shared.config import DLQ_NAME, QUEUE_NAME  # noqa: E402
from shared.queue import connection_parameters, declare_queues  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="show the jobs and leave them where they are")
    args = parser.parse_args()

    connection = pika.BlockingConnection(connection_parameters())
    channel = connection.channel()
    declare_queues(channel)
    channel.confirm_delivery()
    waiting = channel.queue_declare(queue=DLQ_NAME, durable=True, passive=True).method.message_count

    for _ in range(waiting):
        method, _properties, body = channel.basic_get(DLQ_NAME)
        if method is None:
            break
        job = json.loads(body)
        print(f"{job.get('data_id')}  {job.get('last_error', '')}")
        if args.dry_run:
            continue  # unacknowledged messages return to the queue when the connection closes
        job.pop("last_error", None)
        job["retry_count"] = 0
        channel.basic_publish("", QUEUE_NAME, json.dumps(job), pika.BasicProperties(delivery_mode=2), mandatory=True)
        channel.basic_ack(method.delivery_tag)

    connection.close()
    print(f"{waiting} job(s) {'found' if args.dry_run else 'returned to ' + QUEUE_NAME}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
