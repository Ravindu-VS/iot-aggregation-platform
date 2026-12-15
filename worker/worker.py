from __future__ import annotations

import json
import logging
import signal
import sys
import time
from pathlib import Path

# Ensure project root modules are importable when running as worker/worker.py.
PROJECT_ROOT = str(Path(__file__).resolve().parents[1])
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

try:
    import pika
    from pika.exceptions import AMQPError
except ImportError:
    pika = None

    class AMQPError(Exception):
        pass

from backend.exceptions import BackendError, RecordNotFoundError, ValidationError
from backend.services import compute_metrics_summary, compute_summary, mark_completed, mark_failed, mark_processing
from db.alerts import (
    create_alert_states_table_if_not_exists,
    create_alerts_table_if_not_exists,
    get_alert_state,
    upsert_alert,
    upsert_alert_state,
)
from db.database import create_table_if_not_exists
from shared.config import MAX_JOB_RETRIES, METRICS_PORT, QUEUE_NAME, RETRY_BACKOFF_SECONDS
from shared.observability import ALERTS, JOB_DURATION, JOBS, WORKER_CONNECTED, setup_logging
from shared.queue import connection_parameters, declare_queues, publish_dead_letter, publish_job
from shared.storage import fetch_raw_payload

logger = logging.getLogger("worker")
MAX_BACKOFF_SECONDS = 300

ALERT_THRESHOLDS = {
    "temperature": {"type": "high", "value": 40.0, "unit": "°C", "label": "Temperature"},
    "humidity": {"type": "high", "value": 80.0, "unit": "%", "label": "Humidity"},
    "pressure": {"type": "range", "min": 980.0, "max": 1030.0, "unit": "hPa", "label": "Pressure"},
    "ethanol": {"type": "high", "value": 30.0, "unit": "ppm", "label": "Ethanol"},
}


def parse_job_message(body: bytes) -> dict:
    """Parse and validate job message from queue."""
    try:
        payload = json.loads(body.decode("utf-8"))
    except Exception as exc:
        raise ValidationError(f"Invalid job payload format: {exc}") from exc

    data_id = payload.get("data_id")

    if not isinstance(data_id, str) or not data_id.strip():
        raise ValidationError("Job payload missing valid data_id")

    # Node-based metrics processing: object_key and node_id are present
    if "object_key" in payload and "node_id" in payload:
        return {
            "data_id": data_id,
            "sensor_id": payload.get("sensor_id"),
            "node_id": payload.get("node_id"),
            "object_key": payload.get("object_key"),
            "metrics": payload.get("metrics") or {},
            "values": payload.get("values") or [],
            "retry_count": int(payload.get("retry_count", 0)),
            "is_metrics_job": True,
        }

    # Legacy values-based processing
    values = payload.get("values", [])
    if not isinstance(values, list) or len(values) == 0:
        raise ValidationError("Job payload missing non-empty values list or object_key")
    if any(not isinstance(v, (int, float)) for v in values):
        raise ValidationError("All job values must be numeric")

    return {
        "data_id": data_id,
        "sensor_id": payload.get("sensor_id"),
        "values": [float(v) for v in values],
        "retry_count": int(payload.get("retry_count", 0)),
        "is_metrics_job": False,
    }


def process_job(payload: dict) -> dict:
    """Main job processing: compute summary and update database."""
    data_id = payload["data_id"]
    is_metrics_job = payload.get("is_metrics_job", False)

    mark_processing(data_id)

    if is_metrics_job:
        # New metrics-based job processing
        node_id = payload["node_id"]
        object_key = payload.get("object_key")
        metrics = payload.get("metrics", {})
        values = payload.get("values") or []

        # If object_key is present, fetch raw data from object storage
        if object_key:
            raw_payload = fetch_raw_payload(object_key)
            if isinstance(raw_payload, dict):
                metrics = raw_payload.get("metrics") or metrics
                values = raw_payload.get("values") or values

        if not metrics and values:
            # A value-list reading: min/max/avg/count, and no thresholds because the values have no metric name
            return mark_completed(data_id, compute_summary([float(v) for v in values]))

        summary = compute_metrics_summary(metrics, node_id)
        _raise_alerts(payload, summary)
    else:
        # Legacy values-based job processing
        values = payload["values"]
        summary = compute_summary(values)

    return mark_completed(data_id, summary)


def _raise_alerts(payload: dict, summary: dict) -> None:
    """Raise one alert when a metric leaves its range, and re-arm it when the metric returns."""
    data_id = payload.get("data_id")
    sensor_id = payload.get("sensor_id")

    for metric_name, metric_summary in summary.items():
        value = metric_summary.get("latest")
        threshold = ALERT_THRESHOLDS.get(metric_name)
        if not threshold or not isinstance(value, (int, float)):
            continue

        state_id = f"{sensor_id}:{metric_name}"
        alert_state = get_alert_state(state_id) or {}
        is_breached = alert_state.get("status") == "breached"
        state = {"state_id": state_id, "sensor_id": sensor_id, "metric": metric_name}

        message = _evaluate_threshold_message(threshold, float(value))
        if not message:
            if is_breached:
                upsert_alert_state({**state, "status": "normal"})
            continue

        # Avoid duplicate alerts while the metric is already in breached state.
        if is_breached:
            continue

        alert_id = f"{data_id}:{metric_name}"
        # The alert is written before the state: if the worker stops in between, the retry writes the same
        # alert id again. The other order would record "breached" and lose the alert for good.
        upsert_alert({
            "alert_id": alert_id,
            "data_id": data_id,
            "node_id": payload.get("node_id"),
            "sensor_id": sensor_id,
            "metric": metric_name,
            "value": float(value),
            "threshold": threshold,
            "message": message,
            "status": "active",
        })
        upsert_alert_state({**state, "status": "breached", "alert_id": alert_id})
        ALERTS.labels(metric_name).inc()


def _evaluate_threshold_message(threshold: dict, value: float) -> str | None:
    ttype = threshold.get("type")
    if ttype == "high" and value > float(threshold["value"]):
        return f"exceeded threshold ({threshold['value']} {threshold['unit']})"
    if ttype == "low" and value < float(threshold["value"]):
        return f"dropped below threshold ({threshold['value']} {threshold['unit']})"
    if ttype == "range" and (value < float(threshold["min"]) or value > float(threshold["max"])):
        return f"outside range ({threshold['min']}-{threshold['max']} {threshold['unit']})"
    return None


def handle_job_failure(payload: dict, error: Exception) -> str:
    """Handle job failure: retry or mark as failed."""
    data_id = payload.get("data_id", "")
    retry_count = int(payload.get("retry_count", 0))

    if retry_count < MAX_JOB_RETRIES:
        retry_payload = dict(payload)
        retry_payload["retry_count"] = retry_count + 1
        retry_payload["last_error"] = str(error)
        delay = min(RETRY_BACKOFF_SECONDS * 2**retry_count, MAX_BACKOFF_SECONDS)
        publish_job(retry_payload, delay_seconds=delay)
        JOBS.labels("retried").inc()
        logger.warning(
            "Job failed; attempt %s/%s in %ss: %s", retry_payload["retry_count"], MAX_JOB_RETRIES, delay, error,
            extra={"data_id": data_id},
        )
        return "retried"

    publish_dead_letter({**payload, "last_error": str(error)})
    JOBS.labels("dead_lettered").inc()

    if isinstance(data_id, str) and data_id.strip():
        try:
            mark_failed(data_id)
        except BackendError as exc:
            logger.error("Failed to mark %s as failed: %s", data_id, exc)

    logger.error("Job failed every attempt and is in the dead-letter queue", extra={"data_id": data_id})
    return "failed"


def on_message(channel, method, properties, body: bytes) -> None:
    """RabbitMQ message handler. A message is acknowledged only once its outcome is stored somewhere."""
    payload = None
    started = time.perf_counter()
    try:
        payload = parse_job_message(body)
        process_job(payload)
        JOBS.labels("done").inc()
        logger.info("Job processed", extra={"data_id": payload["data_id"], "node_id": payload.get("node_id")})
    except (ValidationError, RecordNotFoundError) as exc:
        JOBS.labels("invalid").inc()
        logger.error("Dropping invalid/unresolvable job: %s", exc)
    except Exception as exc:
        logger.exception("Unexpected worker error while processing message")
        try:
            handle_job_failure(payload, exc)
        except Exception:
            # The retry could not be stored either: hand the message back instead of losing it
            logger.exception("Could not schedule the retry; returning the job to the queue")
            time.sleep(RETRY_BACKOFF_SECONDS)
            channel.basic_nack(delivery_tag=method.delivery_tag, requeue=True)
            return
    finally:
        JOB_DURATION.observe(time.perf_counter() - started)
    channel.basic_ack(delivery_tag=method.delivery_tag)


def _build_connection() -> pika.BlockingConnection:
    if pika is None:
        raise RuntimeError("pika is required for worker queue consumption")
    return pika.BlockingConnection(connection_parameters())


class _Stop(BaseException):
    """Raised by SIGTERM/SIGINT; an unacknowledged job goes back to the queue.

    BaseException, so the job's own `except Exception` blocks do not count a shutdown as a failed job."""


def _on_signal(signum, frame):
    raise _Stop


def _create_tables() -> None:
    while True:
        try:
            create_table_if_not_exists()
            create_alerts_table_if_not_exists()
            create_alert_states_table_if_not_exists()
            return
        except Exception as exc:
            logger.warning("Database unavailable, retrying in %ss: %s", RETRY_BACKOFF_SECONDS, exc)
            time.sleep(RETRY_BACKOFF_SECONDS)


def start_worker_loop() -> None:
    """Start worker: setup DB tables and consume queue messages."""
    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)
    connection = None
    try:
        _create_tables()
        while True:
            try:
                connection = _build_connection()
                channel = connection.channel()
                declare_queues(channel)
                channel.basic_qos(prefetch_count=1)
                channel.basic_consume(queue=QUEUE_NAME, on_message_callback=on_message)
                WORKER_CONNECTED.set(1)
                logger.info("Worker consuming queue: %s", QUEUE_NAME)
                channel.start_consuming()
            except (AMQPError, OSError) as exc:
                WORKER_CONNECTED.set(0)
                logger.warning("RabbitMQ unavailable, retrying in %ss: %r", RETRY_BACKOFF_SECONDS, exc)
                time.sleep(RETRY_BACKOFF_SECONDS)
    except _Stop:
        logger.info("Stop signal received, shutting down")
    finally:
        WORKER_CONNECTED.set(0)
        if connection and connection.is_open:
            connection.close()


if __name__ == "__main__":
    from prometheus_client import start_http_server

    setup_logging("worker")
    start_http_server(METRICS_PORT)
    start_worker_loop()
