"""The AWS entry point must behave like the Flask API."""
import json
from unittest.mock import patch

import pytest

from api import lambda_handler

READING = {"node_id": "NODE_TH", "sensor_id": "SENSOR-LAMBDA", "metrics": {"temperature": 21.5}}


def call(method, path, body=None, query=None, headers=None):
    event = {"httpMethod": method, "path": path, "queryStringParameters": query, "headers": headers,
             "body": body if isinstance(body, str) else json.dumps(body) if body is not None else None}
    response = lambda_handler.handler(event, None)
    return response["statusCode"], json.loads(response["body"])


@pytest.fixture(autouse=True)
def queue():
    with patch("api.lambda_handler.publish_job") as publish:
        yield publish


def test_ingest_then_read_back(queue):
    status, body = call("POST", "/data", READING)
    assert status == 202
    assert queue.call_args[0][0]["metrics"] == READING["metrics"]
    assert call("GET", "/summary", query={"id": body["data_id"]})[1]["sensor_id"] == "SENSOR-LAMBDA"
    assert body["data_id"] in [r["data_id"] for r in call("GET", "/list")[1]["data"]]


def test_value_list_is_passed_to_the_worker(queue):
    call("POST", "/data", {"node_id": "N", "sensor_id": "S", "values": [1, 2]})
    assert queue.call_args[0][0]["values"] == [1, 2]


@pytest.mark.parametrize("method, path, body, query, expected", [
    ("GET", "/health", None, None, 200),
    ("POST", "/data", "not json", None, 400),
    ("POST", "/data", {"sensor_id": "S"}, None, 400),
    ("GET", "/summary", None, None, 400),
    ("GET", "/summary", None, {"id": "missing"}, 404),
    ("DELETE", "/alerts/missing", None, None, 404),
    ("GET", "/nope", None, None, 404),
])
def test_status_codes(method, path, body, query, expected):
    assert call(method, path, body, query)[0] == expected


def test_api_key():
    with patch("api.lambda_handler.DEVICE_API_KEY", "s3cret"):
        assert call("POST", "/data", READING)[0] == 401
        assert call("POST", "/data", READING, headers={"x-api-key": "s3cret"})[0] == 202


def test_internal_errors_do_not_leak_details(queue):
    queue.side_effect = RuntimeError("amqp://user:password@host")
    status, body = call("POST", "/data", READING)
    assert status == 500 and "password" not in json.dumps(body)
