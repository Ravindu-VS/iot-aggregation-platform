"""Tests run against a local AWS emulator (moto), so they need no Docker and no AWS account.

Environment variables are set before any project module is imported, because shared/config.py reads them once.
"""
import os
import socket

import pytest
from moto.server import ThreadedMotoServer


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


_PORT = _free_port()
_ENDPOINT = f"http://127.0.0.1:{_PORT}"
os.environ.update(
    USE_LOCAL="true",
    DYNAMO_ENDPOINT=_ENDPOINT,
    S3_ENDPOINT=_ENDPOINT,
    S3_ACCESS_KEY="test",
    S3_SECRET_KEY="test",
    AWS_ACCESS_KEY_ID="test",
    AWS_SECRET_ACCESS_KEY="test",
    RETRY_BACKOFF_SECONDS="1",
    MAX_JOB_RETRIES="2",
)

_server = ThreadedMotoServer(ip_address="127.0.0.1", port=_PORT, verbose=False)
_server.start()


@pytest.fixture(scope="session", autouse=True)
def storage():
    from db.alerts import create_alert_states_table_if_not_exists, create_alerts_table_if_not_exists
    from db.database import create_table_if_not_exists
    from shared.storage import ensure_bucket_exists

    create_table_if_not_exists()
    create_alerts_table_if_not_exists()
    create_alert_states_table_if_not_exists()
    assert ensure_bucket_exists()
    yield
    _server.stop()
