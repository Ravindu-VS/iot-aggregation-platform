from __future__ import annotations

import os
import threading
from datetime import UTC, datetime
from decimal import Decimal

from db.database import _build_boto_kwargs, _dynamo_endpoint, _is_local_mode

try:
    import boto3
    from boto3.dynamodb.conditions import Attr
    from botocore.exceptions import ClientError

    from db.newest import create_table, query_newest
except ImportError:
    boto3 = None
    ClientError = Exception


ACTIVE = "active"
_IN_MEMORY_ALERTS: dict[str, dict] = {}
_IN_MEMORY_ALERT_STATES: dict[str, dict] = {}

_local = threading.local()  # boto3 resources are not thread safe: one table handle per thread


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _alerts_table_name() -> str:
    return os.getenv("ALERTS_TABLE", "iot_alerts")


def _alert_states_table_name() -> str:
    return os.getenv("ALERT_STATES_TABLE", "iot_alert_states")


def _to_dynamo_value(value):
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: _to_dynamo_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_to_dynamo_value(v) for v in value]
    return value


def _from_dynamo_value(value):
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        return float(value)
    if isinstance(value, dict):
        return {k: _from_dynamo_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_from_dynamo_value(v) for v in value]
    return value


def _using_in_memory() -> bool:
    return boto3 is None


def _get_table(name: str):
    signature = (name, _is_local_mode(), _dynamo_endpoint())
    tables = _local.__dict__.setdefault("tables", {})
    if signature not in tables:
        session = boto3.session.Session()
        tables[signature] = session.resource("dynamodb", **_build_boto_kwargs()).Table(name)
    return tables[signature]


def _get_alerts_table():
    return None if _using_in_memory() else _get_table(_alerts_table_name())


def _get_states_table():
    return None if _using_in_memory() else _get_table(_alert_states_table_name())


def _create_table_if_not_exists(table_name: str, key_name: str) -> bool:
    if _using_in_memory():
        return True

    client = boto3.client("dynamodb", **_build_boto_kwargs())
    try:
        client.create_table(
            TableName=table_name,
            KeySchema=[{"AttributeName": key_name, "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": key_name, "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
    except Exception as exc:
        if isinstance(exc, ClientError):
            code = exc.response.get("Error", {}).get("Code")
            if code == "ResourceInUseException":
                return True
        raise
    return True


def create_alerts_table_if_not_exists() -> bool:
    if not _using_in_memory():
        resource = boto3.resource("dynamodb", **_build_boto_kwargs())
        create_table(resource, _alerts_table_name(), "alert_id", ACTIVE, only=Attr("status").eq("active"))
    return True


def create_alert_states_table_if_not_exists() -> bool:
    return _create_table_if_not_exists(_alert_states_table_name(), "state_id")


def upsert_alert(alert_data: dict) -> dict:
    alert_id = alert_data.get("alert_id")
    if not isinstance(alert_id, str) or not alert_id.strip():
        raise ValueError("alert_id is required")

    item = {
        "alert_id": alert_id,
        "data_id": alert_data.get("data_id"),
        "node_id": alert_data.get("node_id"),
        "sensor_id": alert_data.get("sensor_id"),
        "metric": alert_data.get("metric"),
        "value": float(alert_data.get("value", 0.0)),
        "message": alert_data.get("message", ""),
        "threshold": alert_data.get("threshold", {}),
        "status": "active",
        "timestamp": alert_data.get("timestamp") or _now_iso(),
        "cleared_at": None,
        "feed": ACTIVE,
    }

    if _using_in_memory():
        _IN_MEMORY_ALERTS[alert_id] = item
        return item

    _get_alerts_table().put_item(Item=_to_dynamo_value(item))
    return item


def get_alert(alert_id: str) -> dict | None:
    if _using_in_memory():
        return _IN_MEMORY_ALERTS.get(alert_id)

    response = _get_alerts_table().get_item(Key={"alert_id": alert_id})
    item = response.get("Item")
    if not item:
        return None
    return _from_dynamo_value(item)


def list_active_alerts(limit: int = 500) -> list[dict]:
    """The newest active alerts, newest first."""
    if _using_in_memory():
        active = [item for item in _IN_MEMORY_ALERTS.values() if item["status"] == "active"]
        return sorted(active, key=lambda item: item["timestamp"], reverse=True)[:limit]

    return [_from_dynamo_value(item) for item in query_newest(_get_alerts_table(), ACTIVE, limit)]


def clear_alert(alert_id: str) -> dict | None:
    existing = get_alert(alert_id)
    if not existing:
        return None

    existing["status"] = "cleared"
    existing["cleared_at"] = _now_iso()
    existing.pop("feed", None)      # takes it out of the index

    if _using_in_memory():
        _IN_MEMORY_ALERTS[alert_id] = existing
        return existing

    _get_alerts_table().put_item(Item=_to_dynamo_value(existing))
    return existing


def upsert_alert_state(state_data: dict) -> dict:
    state_id = state_data.get("state_id")
    if not isinstance(state_id, str) or not state_id.strip():
        raise ValueError("state_id is required")

    item = {
        "state_id": state_id,
        "status": state_data.get("status", "normal"),
        "sensor_id": state_data.get("sensor_id"),
        "metric": state_data.get("metric"),
        "alert_id": state_data.get("alert_id"),
        "updated_at": _now_iso(),
    }

    if _using_in_memory():
        _IN_MEMORY_ALERT_STATES[state_id] = item
        return item

    _get_states_table().put_item(Item=_to_dynamo_value(item))
    return item


def get_alert_state(state_id: str) -> dict | None:
    if _using_in_memory():
        return _IN_MEMORY_ALERT_STATES.get(state_id)

    response = _get_states_table().get_item(Key={"state_id": state_id})
    item = response.get("Item")
    if not item:
        return None
    return _from_dynamo_value(item)
