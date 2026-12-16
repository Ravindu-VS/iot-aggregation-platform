"""Tests for the behaviour the operations side depends on: storage, retries, probes, metrics, logs, API key."""
from __future__ import annotations

import json
import logging
import sys
from unittest.mock import MagicMock, patch

import pytest

from api.app import app
from backend.exceptions import ValidationError
from backend.services import get_summary_by_id
from backend.validators import validate_sensor_payload
from db import alerts
from db.newest import query_newest
from shared.observability import JsonFormatter
from shared.storage import fetch_raw_payload
from worker import lambda_handler as worker_lambda
from worker.worker import handle_job_failure, on_message, parse_job_message, process_job

READING = {"node_id": "NODE_TH", "sensor_id": "SENSOR-TH-01", "metrics": {"temperature": 22.5, "humidity": 45.0}}


@pytest.fixture
def client():
    app.config["TESTING"] = True
    app.config["DEVICE_API_KEY"] = ""
    with app.test_client() as c:
        yield c
    app.config["DEVICE_API_KEY"] = ""


def _post(client, payload, **headers):
    """POST a reading and return (response, the job that went to the queue)."""
    with patch("api.app.publish_job") as publish:
        response = client.post("/data", json=payload, headers=headers)
    return response, publish.call_args[0][0] if publish.called else None


def _work(job):
    return process_job(parse_job_message(json.dumps(job).encode()))


# --- the whole path on real (emulated) storage ---------------------------------------------------------------

def test_reading_goes_from_api_to_summary(client):
    response, job = _post(client, READING)
    assert response.status_code == 202
    assert fetch_raw_payload(job["object_key"]) == READING, "the raw payload must reach object storage"

    _work(job)
    record = client.get(f"/summary?id={response.json['data_id']}").json
    assert record["status"] == "done"
    assert record["summary"]["temperature"]["latest"] == 22.5


def test_value_list_reading_gets_statistics(client):
    _, job = _post(client, {"node_id": "N1", "sensor_id": "S1", "values": [20, 21, 25]})
    assert _work(job)["summary"] == {"min": 20, "max": 25, "avg": 22, "count": 3}


def test_value_list_survives_object_storage_outage(client):
    _, job = _post(client, {"node_id": "N1", "sensor_id": "S1", "values": [1, 3]})
    with patch("worker.worker.fetch_raw_payload", return_value=None):
        assert _work(job)["summary"]["avg"] == 2


def test_alert_is_raised_once_per_breach(client):
    hot = {"node_id": "N_HOT", "sensor_id": "S-HOT", "metrics": {"temperature": 45}}

    def active():
        return [a for a in alerts.list_active_alerts() if a["sensor_id"] == "S-HOT"]

    for _ in range(3):
        _work(_post(client, hot)[1])
    assert len(active()) == 1
    _work(_post(client, {**hot, "metrics": {"temperature": 20}})[1])   # back in range: re-armed
    _work(_post(client, hot)[1])
    assert len(active()) == 2


def test_crash_between_alert_and_state_does_not_lose_the_alert(client):
    _, job = _post(client, {"node_id": "N2", "sensor_id": "S-CRASH", "metrics": {"temperature": 50}})
    with patch("worker.worker.upsert_alert_state", side_effect=RuntimeError("worker died")), pytest.raises(RuntimeError):
        _work(job)
    _work(job)   # redelivered
    assert [a["data_id"] for a in alerts.list_active_alerts() if a["sensor_id"] == "S-CRASH"] == [job["data_id"]]


def test_newest_reads_on_until_the_limit():
    table = MagicMock()     # one DynamoDB answer stops at 1 MB
    table.query.side_effect = [{"Items": [1, 2], "LastEvaluatedKey": {"data_id": "2"}}, {"Items": [3]}]
    assert query_newest(table, "readings", 10) == [1, 2, 3]
    assert table.query.call_args.kwargs["ExclusiveStartKey"] == {"data_id": "2"}
    assert table.query.call_args.kwargs["Limit"] == 8


def test_list_is_newest_first_and_limited(client):
    ids = [_post(client, READING)[0].json["data_id"] for _ in range(3)]
    listed = [r["data_id"] for r in client.get("/list?limit=2").json]
    assert listed == ids[:0:-1]


# --- worker: no job may disappear ----------------------------------------------------------------------------

def test_retry_delay_doubles():
    with patch("worker.worker.publish_job") as publish:
        for attempt in range(2):
            handle_job_failure({"data_id": "x", "values": [1], "retry_count": attempt}, RuntimeError("boom"))
    assert [c.kwargs["delay_seconds"] for c in publish.call_args_list] == [1, 2]


def test_message_returns_to_the_queue_when_the_retry_cannot_be_stored():
    channel, method = MagicMock(), MagicMock(delivery_tag=7)
    body = json.dumps({"data_id": "x", "values": [1]}).encode()
    with patch("worker.worker.process_job", side_effect=RuntimeError("db down")), \
         patch("worker.worker.publish_job", side_effect=RuntimeError("broker down")), \
         patch("worker.worker.time.sleep"):
        on_message(channel, method, None, body)
    channel.basic_ack.assert_not_called()
    channel.basic_nack.assert_called_once_with(delivery_tag=7, requeue=True)


def test_lambda_fails_the_invocation_when_the_retry_cannot_be_stored():
    event = {"Records": [{"body": json.dumps({"data_id": "x", "values": [1]})}]}
    with patch("worker.lambda_handler.process_job", side_effect=RuntimeError("db down")), \
         patch("worker.worker.publish_job", side_effect=RuntimeError("sqs down")), pytest.raises(RuntimeError):
        worker_lambda.handler(event, None)


# --- input validation ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("change", [
    {"sensor_id": "<img src=x onerror=alert(1)>"},
    {"node_id": "../../etc"},
    {"metrics": {"<b>": 1}},
    {"metrics": {"temperature": float("nan")}},
    {"metrics": {"temperature": True}},
    {"metrics": {}},
    {"metrics": {f"m{i}": 1 for i in range(51)}},
])
def test_unsafe_input_is_rejected(change):
    with pytest.raises(ValidationError):
        validate_sensor_payload({**READING, **change})


def test_non_object_body_is_a_client_error(client):
    assert client.post("/data", json=[1, 2]).status_code == 400


# --- operations endpoints ------------------------------------------------------------------------------------

def test_api_key(client):
    app.config["DEVICE_API_KEY"] = "s3cret"
    assert _post(client, READING)[0].status_code == 401
    assert _post(client, READING, **{"X-API-Key": "wrong"})[0].status_code == 401
    assert _post(client, READING, **{"X-API-Key": "s3cret"})[0].status_code == 202
    assert client.get("/list").status_code == 200, "the dashboard reads without a device key"


def test_readiness_names_the_broken_dependency(client):
    with patch("api.app.check_queue"):
        assert client.get("/health/ready").status_code == 200
    with patch("api.app.check_queue", side_effect=OSError("refused")):
        response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json["checks"] == {"database": "ok", "queue": "unavailable"}
    assert client.get("/health/live").status_code == 200, "a broken dependency must not restart the API"


def test_metrics_use_route_templates(client):
    client.delete("/alerts/abc123")
    _post(client, READING)
    text = client.get("/metrics").text
    assert 'route="/alerts/<alert_id>"' in text and "abc123" not in text
    assert "iot_readings_ingested_total" in text


def test_preflight_and_unknown_path(client):
    assert client.options("/data").status_code == 204
    assert client.get("/nope").status_code == 404


def test_log_line_is_json_with_context():
    try:
        raise ValueError("bad")
    except ValueError:
        record = logging.LogRecord("api", logging.ERROR, "f", 1, "failed %s", ("now",), sys.exc_info())
    record.data_id = "d1"
    entry = json.loads(JsonFormatter("api").format(record))
    assert (entry["msg"], entry["service"], entry["data_id"]) == ("failed now", "api", "d1")
    assert "ValueError: bad" in entry["exception"]


def test_summary_of_unknown_record_is_404(client):
    assert client.get("/summary?id=missing").status_code == 404
    with pytest.raises(Exception, match="not found"):
        get_summary_by_id("missing")
