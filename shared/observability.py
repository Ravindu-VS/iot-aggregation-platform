"""Structured logs and Prometheus metrics shared by the API and the worker.

Metrics are optional at import time so the Lambda bundle keeps working without prometheus_client.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time

try:
    from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram
except ImportError:  # Lambda: CloudWatch collects the metrics there
    CollectorRegistry = None


class JsonFormatter(logging.Formatter):
    """One JSON object per line, so Loki/Elasticsearch can filter on fields."""

    def __init__(self, service: str):
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + f".{int(record.msecs):03d}Z",
            "level": record.levelname,
            "service": self.service,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key in ("data_id", "node_id", "request_id", "method", "path", "status", "duration_ms"):
            value = getattr(record, key, None)
            if value is not None:
                entry[key] = value
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


def setup_logging(service: str) -> None:
    """Configure the root logger. LOG_FORMAT=text gives readable lines for local debugging."""
    handler = logging.StreamHandler(sys.stdout)
    if os.getenv("LOG_FORMAT", "json").lower() == "json":
        handler.setFormatter(JsonFormatter(service))
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())
    # pika logs every connection step at INFO
    logging.getLogger("pika").setLevel(logging.WARNING)


class _NoopMetric:
    def labels(self, *_, **__):
        return self

    def inc(self, *_):
        pass

    def set(self, *_):
        pass

    def observe(self, *_):
        pass

    def set_to_current_time(self):
        pass


if CollectorRegistry is None:
    HTTP_REQUESTS = HTTP_LATENCY = INGESTED = JOBS = JOB_DURATION = ALERTS = _NoopMetric()
    LAST_READING = STORAGE_FAILURES = WORKER_CONNECTED = _NoopMetric()
else:
    HTTP_REQUESTS = Counter("iot_http_requests_total", "HTTP requests", ["method", "route", "status"])
    HTTP_LATENCY = Histogram(
        "iot_http_request_duration_seconds", "HTTP request latency", ["method", "route"],
        buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
    )
    INGESTED = Counter("iot_readings_ingested_total", "Accepted sensor readings")
    LAST_READING = Gauge("iot_last_reading_timestamp_seconds", "Unix time of the last accepted reading")
    STORAGE_FAILURES = Counter("iot_raw_storage_failures_total", "Raw payloads that object storage did not accept")
    JOBS = Counter("iot_jobs_total", "Worker jobs by outcome", ["outcome"])
    JOB_DURATION = Histogram("iot_job_duration_seconds", "Time to process one job")
    ALERTS = Counter("iot_threshold_alerts_total", "Threshold alerts raised", ["metric"])
    WORKER_CONNECTED = Gauge("iot_worker_connected", "1 while the worker is consuming from the queue")
