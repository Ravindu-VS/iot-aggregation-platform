import os


def _getenv_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() == "true"


def is_local_mode() -> bool:
    """Check if running in local development mode."""
    return _getenv_bool("USE_LOCAL", True)

QUEUE_NAME = os.getenv("QUEUE_NAME", "iot-jobs")
RABBITMQ_URL = os.getenv("RABBITMQ_URL", "amqp://guest:guest@rabbitmq:5672/")
MAX_JOB_RETRIES = int(os.getenv("MAX_JOB_RETRIES", "3"))
RETRY_BACKOFF_SECONDS = int(os.getenv("RETRY_BACKOFF_SECONDS", "2"))
RETRY_QUEUE_NAME = f"{QUEUE_NAME}-retry"   # waits out the back-off, then returns to QUEUE_NAME
DLQ_NAME = f"{QUEUE_NAME}-dlq"             # jobs that failed every attempt, kept for inspection

BUCKET_NAME = os.getenv("BUCKET_NAME", "iot-data-bucket")
MINIO_ENDPOINT = os.getenv("MINIO_ENDPOINT", "http://minio:9000")
MINIO_ACCESS_KEY = os.getenv("MINIO_ACCESS_KEY", "minioadmin")
MINIO_SECRET_KEY = os.getenv("MINIO_SECRET_KEY", "minioadmin")

DYNAMO_TABLE = os.getenv("DYNAMO_TABLE", "iot_data")
ALERTS_TABLE = os.getenv("ALERTS_TABLE", "iot_alerts")
ALERT_STATES_TABLE = os.getenv("ALERT_STATES_TABLE", "iot_alert_states")
DYNAMO_ENDPOINT = os.getenv("DYNAMO_ENDPOINT", "http://dynamodb-local:8000")
AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
SQS_QUEUE_URL = os.getenv("SQS_QUEUE_URL", "")
SQS_DLQ_URL = os.getenv("SQS_DLQ_URL", "")

API_PORT = int(os.getenv("API_PORT", "5000"))
# When set, POST /data needs the header X-API-Key with this value.
DEVICE_API_KEY = os.getenv("DEVICE_API_KEY", "")
METRICS_PORT = int(os.getenv("METRICS_PORT", "9100"))
USE_LOCAL = is_local_mode()
