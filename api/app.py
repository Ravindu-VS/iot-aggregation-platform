import hmac
import logging
import os
import sys
import time
import uuid
from pathlib import Path

from flask import Flask, Response, g, jsonify, request
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

# Ensure project root modules (backend/, db/, shared/) are importable.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.exceptions import BackendError, RecordNotFoundError, ValidationError
from backend.services import (
    get_summary_by_id,
    ingest_sensor_payload,
    mark_failed,
)
from backend.services import list_uploads as service_list_uploads
from db.alerts import (
    clear_alert,
    create_alert_states_table_if_not_exists,
    create_alerts_table_if_not_exists,
    list_alerts,
)
from db.database import check_database, create_table_if_not_exists
from shared.config import API_PORT, DEVICE_API_KEY
from shared.observability import HTTP_LATENCY, HTTP_REQUESTS, INGESTED, LAST_READING, setup_logging
from shared.queue import check_queue, publish_job
from shared.storage import ensure_bucket_exists

setup_logging("api")
logger = logging.getLogger("api")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024  # a reading is a few hundred bytes; refuse anything above 1 MB
app.config["DEVICE_API_KEY"] = DEVICE_API_KEY

DEFAULT_LIST_LIMIT = 1000
MAX_LIST_LIMIT = 10_000
# Probes and scrapes arrive every few seconds: measure them, but keep them out of the log
QUIET_PATHS = {"/health", "/health/live", "/health/ready", "/metrics"}


@app.before_request
def start_timer():
    g.started = time.perf_counter()
    g.request_id = request.headers.get("X-Request-ID", "")[:64] or uuid.uuid4().hex


@app.after_request
def record_request(response):
    elapsed = time.perf_counter() - g.get("started", time.perf_counter())
    # The route template, not the raw path: raw paths would create one time series per alert id
    route = request.url_rule.rule if request.url_rule else "unmatched"
    HTTP_REQUESTS.labels(request.method, route, response.status_code).inc()
    HTTP_LATENCY.labels(request.method, route).observe(elapsed)
    response.headers["X-Request-ID"] = g.get("request_id", "")
    if request.path not in QUIET_PATHS:
        logger.info("request", extra={
            "request_id": g.get("request_id"), "method": request.method, "path": request.path,
            "status": response.status_code, "duration_ms": round(elapsed * 1000, 1),
        })
    return response


@app.after_request
def add_cors_headers(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type,Authorization,X-API-Key"
    response.headers["Access-Control-Allow-Methods"] = "GET,POST,DELETE,OPTIONS"
    return response


@app.before_request
def options_preflight():
    """Answer CORS preflight for every path. A catch-all OPTIONS route would turn unknown URLs into 405."""
    if request.method == "OPTIONS":
        return "", 204
    return None


# Defer database initialization to avoid connection errors during testing
# when the database service isn't running
_db_initialized = False

def _ensure_db_initialized():
    """Initialize database on first request if not already done."""
    global _db_initialized
    if not _db_initialized:
        try:
            create_table_if_not_exists()
            create_alerts_table_if_not_exists()
            create_alert_states_table_if_not_exists()
            # Without the bucket every raw payload would be dropped
            if not ensure_bucket_exists():
                raise RuntimeError("object storage bucket is not available")
            _db_initialized = True
        except Exception as exc:
            logger.warning(f"Failed to initialize storage, will retry: {exc}")


def initialize(attempts: int = 30, delay_seconds: float = 2.0) -> None:
    """Create tables and bucket at start-up, waiting for the local services to come up."""
    for _ in range(attempts):
        _ensure_db_initialized()
        if _db_initialized:
            return
        time.sleep(delay_seconds)
    logger.error("Storage is still unavailable; the readiness probe keeps this instance out of service")


def _with_db_recovery(operation_name: str, operation):
    """Run a DB-backed operation and retry once after table recovery if needed."""
    global _db_initialized

    try:
        return operation()
    except BackendError as exc:
        if "ResourceNotFoundException" not in str(exc):
            raise

        logger.warning(
            "%s failed due to missing table. Attempting table recovery.",
            operation_name,
        )

        try:
            create_table_if_not_exists()
            _db_initialized = True
        except Exception as init_exc:
            logger.error("Table recovery failed for %s: %s", operation_name, init_exc)
            raise

        return operation()


# ============================================================================
# Health & Status Endpoints
# ============================================================================


@app.route("/health", methods=["GET"])
def health():
    """
    Liveness: the process answers. Dependencies are checked by /health/ready.

    Returns:
        200 OK with status "ok"
    """
    return jsonify({"status": "ok"}), 200


@app.route("/health/live", methods=["GET"])
def live():
    return jsonify({"status": "ok"}), 200


@app.route("/health/ready", methods=["GET"])
def ready():
    """Readiness: 200 only when the database and the queue answer, so traffic goes to working instances."""
    checks = {}
    for name, check in (("database", check_database), ("queue", check_queue)):
        try:
            check()
            checks[name] = "ok"
        except Exception as exc:
            logger.warning("Readiness check failed for %s: %s", name, exc)
            checks[name] = "unavailable"
    healthy = all(state == "ok" for state in checks.values())
    return jsonify({"status": "ok" if healthy else "degraded", "checks": checks}), 200 if healthy else 503


@app.route("/metrics", methods=["GET"])
def metrics():
    """Prometheus metrics. Not routed through the public nginx proxy."""
    return Response(generate_latest(), content_type=CONTENT_TYPE_LATEST)


# ============================================================================
# Data Ingestion Endpoints
# ============================================================================


@app.route("/data", methods=["POST"])
def receive_data():
    """
    Ingest sensor data for processing.

    This endpoint accepts sensor readings, validates them, stores the record,
    and queues a processing job. Processing happens asynchronously via the worker.

    Request JSON:
        {
            "sensor_id": "string (required, non-empty)",
            "values": [number...] (required, non-empty list)
        }

    Returns:
        202 Accepted: { "data_id": "uuid", "status": "pending" }
        400 Bad Request: { "error": "validation error message" }
        500 Internal Server Error: { "error": "server error message" }
    """
    expected_key = app.config["DEVICE_API_KEY"]
    if expected_key and not hmac.compare_digest(request.headers.get("X-API-Key", "").encode(), expected_key.encode()):
        return jsonify({"error": "missing or invalid X-API-Key"}), 401

    # Parse and validate request
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        body = {}

    # Log the request
    logger.info(f"Received POST /data with sensor_id={body.get('sensor_id')}, node_id={body.get('node_id')}")

    record = None
    try:
        # Step 1: Ingest and validate payload
        record = _with_db_recovery("ingest_sensor_payload", lambda: ingest_sensor_payload(body))
        logger.info(f"Record created with data_id={record['data_id']}, node_id={record.get('node_id')}")

        # Step 2: Publish job to queue with object_key for worker to fetch raw data
        job_payload = {
            "data_id": record["data_id"],
            "sensor_id": record.get("sensor_id"),
            "node_id": record.get("node_id"),
            "object_key": record.get("object_key"),
            "metrics": record.get("metrics", {}),
            "retry_count": 0,
        }
        if not job_payload["metrics"] and body.get("values"):
            job_payload["values"] = body["values"]
        publish_job(job_payload)
        INGESTED.inc()
        LAST_READING.set_to_current_time()
        logger.info(f"Job published for data_id={record['data_id']} with object_key={record.get('object_key')}")

    except ValidationError as exc:
        # Validation failed on request
        logger.warning(f"Validation error: {exc}")
        return jsonify({"error": str(exc)}), 400

    except BackendError as exc:
        # Backend operation failed during record creation/retrieval
        logger.error(f"Backend error: {exc}")
        return jsonify({"error": str(exc)}), 500

    except Exception as exc:
        # Unexpected error - try to mark record as failed if it exists
        logger.error(f"Unexpected error during ingestion: {exc}", exc_info=True)
        if record and record.get("data_id"):
            try:
                mark_failed(record["data_id"])
                logger.info(f"Marked record {record['data_id']} as failed")
            except BackendError as cleanup_exc:
                logger.error(f"Failed to mark record as failed: {cleanup_exc}")

        return jsonify({"error": "Failed to enqueue processing job"}), 500

    # Success - return 202 Accepted
    response = {
        "data_id": record["data_id"],
        "status": record.get("status", "pending")
    }
    return jsonify(response), 202


# ============================================================================
# Query Endpoints
# ============================================================================


@app.route("/summary", methods=["GET"])
def summary():
    """
    Retrieve summary statistics for a specific data upload.

    Query Parameters:
        id (required): The data_id to retrieve

    Returns:
        200 OK with full record including summary (if processing complete)
        400 Bad Request: Missing or invalid id parameter
        404 Not Found: Record with given id does not exist
        500 Internal Server Error: Database error
    """
    data_id = request.args.get("id")

    # Validate query parameter
    if not data_id:
        logger.warning("GET /summary called without id parameter")
        return jsonify({"error": "id is required"}), 400

    logger.info(f"Retrieving summary for data_id={data_id}")

    try:
        # Retrieve record from database
        record = _with_db_recovery("get_summary_by_id", lambda: get_summary_by_id(data_id))
        logger.info(f"Retrieved record {data_id} with status={record.get('status')}")

    except RecordNotFoundError:
        logger.warning(f"Record not found: {data_id}")
        return jsonify({"error": "not found"}), 404

    except BackendError as exc:
        logger.error(f"Backend error retrieving record {data_id}: {exc}")
        return jsonify({"error": str(exc)}), 500

    return jsonify(record), 200


@app.route("/list", methods=["GET"])
def list_uploads():
    """
    Retrieve all sensor data records.

    Returns the newest records first, regardless of processing status.

    Query Parameters:
        limit (optional): maximum number of records, 1000 by default, 10000 at most

    Returns:
        200 OK with list of records: [{ "data_id": "...", ... }]
        500 Internal Server Error: { "error": "database error message" }
    """
    limit = request.args.get("limit", DEFAULT_LIST_LIMIT, type=int)
    limit = max(1, min(limit, MAX_LIST_LIMIT))

    try:
        records = _with_db_recovery("list_uploads", service_list_uploads)
        records = sorted(records, key=lambda r: r.get("timestamp") or "", reverse=True)[:limit]
        logger.info(f"Retrieved {len(records)} records")
        return jsonify(records), 200

    except BackendError as exc:
        logger.error(f"Backend error listing records: {exc}")
        return jsonify({"error": str(exc)}), 500


@app.route("/alerts", methods=["GET"])
def get_alerts():
    """List persisted active alerts."""
    try:
        alerts = list_alerts(active_only=True)
        return jsonify({"data": alerts}), 200
    except Exception as exc:
        logger.error(f"Error listing alerts: {exc}")
        return jsonify({"error": str(exc)}), 500


@app.route("/alerts/<alert_id>", methods=["DELETE"])
def dismiss_alert(alert_id: str):
    """Clear one alert by id while preserving history."""
    if not alert_id:
        return jsonify({"error": "alert_id is required"}), 400

    try:
        cleared = clear_alert(alert_id)
        if not cleared:
            return jsonify({"error": "not found"}), 404
        return jsonify({"status": "cleared", "alert_id": alert_id}), 200
    except Exception as exc:
        logger.error(f"Error clearing alert {alert_id}: {exc}")
        return jsonify({"error": str(exc)}), 500


# ============================================================================
# Error Handlers
# ============================================================================


@app.errorhandler(404)
def not_found(error):
    """Handle 404 errors."""
    logger.warning(f"404 Not Found: {request.path}")
    return jsonify({"error": "endpoint not found"}), 404


@app.errorhandler(405)
def method_not_allowed(error):
    """Handle 405 Method Not Allowed errors."""
    logger.warning(f"405 Method Not Allowed: {request.method} {request.path}")
    return jsonify({"error": "method not allowed"}), 405


@app.errorhandler(500)
def internal_error(error):
    """Handle 500 Internal Server Error."""
    logger.error(f"500 Internal Server Error: {error}", exc_info=True)
    return jsonify({"error": "internal server error"}), 500


# ============================================================================
# Application Entry Point
# ============================================================================


if __name__ == "__main__":
    # Development only. Containers run gunicorn (api/gunicorn.conf.py).
    initialize(attempts=1)
    app.run(host=os.getenv("API_HOST", "127.0.0.1"), port=API_PORT)
