from db import database, alerts


def test_insert_record_stores_data():
    data_id = "test-id"
    database.insert_record(data_id, "sensor-1", "NODE_TH", "uploads/test-id.json")
    record = database.get_record(data_id)
    assert record is not None
    assert record["data_id"] == data_id


def test_upsert_alert_creates_new_alert():
    alert_data = {
        "alert_id": "test-data-id:temperature",
        "data_id": "test-data-id",
        "node_id": "NODE_TH",
        "sensor_id": "SENSOR-TH-01",
        "metric": "temperature",
        "value": 45.5,
        "message": "exceeded threshold (40.0 °C)",
        "threshold": {
            "type": "high",
            "value": 40.0,
            "unit": "°C",
            "label": "Temperature"
        },
        "timestamp": "2025-04-21T10:30:45.123Z"
    }
    
    alerts.upsert_alert(alert_data)
    alert = alerts.get_alert(alert_data["alert_id"])
    assert alert is not None
    assert alert["alert_id"] == alert_data["alert_id"]
    assert alert["status"] == "active"
    assert alert["cleared_at"] is None


def test_upsert_alert_updates_existing_alert():
    alert_id = "test-data-id:temperature"
    initial_data = {
        "alert_id": alert_id,
        "data_id": "test-data-id",
        "node_id": "NODE_TH",
        "sensor_id": "SENSOR-TH-01",
        "metric": "temperature",
        "value": 45.5,
        "message": "exceeded threshold (40.0 °C)",
        "threshold": {
            "type": "high",
            "value": 40.0,
            "unit": "°C",
            "label": "Temperature"
        },
        "timestamp": "2025-04-21T10:30:45.123Z"
    }
    
    # Create initial alert
    alerts.upsert_alert(initial_data)
    
    # Update with new value
    updated_data = initial_data.copy()
    updated_data["value"] = 50.0
    updated_data["message"] = "exceeded threshold (40.0 °C)"
    alerts.upsert_alert(updated_data)
    
    alert = alerts.get_alert(alert_id)
    assert alert["value"] == 50.0
    assert alert["status"] == "active"


def test_list_alerts_returns_active_alerts():
    # Create multiple alerts
    alert1 = {
        "alert_id": "SENSOR-TH-01:temperature",
        "data_id": "data1",
        "node_id": "NODE_TH",
        "sensor_id": "SENSOR-TH-01",
        "metric": "temperature",
        "value": 45.5,
        "message": "exceeded threshold",
        "threshold": {"type": "high", "value": 40.0, "unit": "°C", "label": "Temperature"},
        "timestamp": "2025-04-21T10:30:45.123Z"
    }
    alert2 = {
        "alert_id": "SENSOR-TH-01:humidity",
        "data_id": "data2",
        "node_id": "NODE_TH",
        "sensor_id": "SENSOR-TH-01",
        "metric": "humidity",
        "value": 90.0,
        "message": "exceeded threshold",
        "threshold": {"type": "high", "value": 80.0, "unit": "%", "label": "Humidity"},
        "timestamp": "2025-04-21T10:35:45.123Z"
    }
    
    alerts.upsert_alert(alert1)
    alerts.upsert_alert(alert2)
    
    active_alerts = alerts.list_active_alerts()
    assert len(active_alerts) >= 2  # May have alerts from other tests
    alert_ids = [a["alert_id"] for a in active_alerts]
    assert alert1["alert_id"] in alert_ids
    assert alert2["alert_id"] in alert_ids


def test_clear_alert_marks_as_cleared():
    alert_id = "SENSOR-TH-01:temperature"
    alert_data = {
        "alert_id": alert_id,
        "data_id": "clear-test-data-id",
        "node_id": "NODE_TH",
        "sensor_id": "SENSOR-TH-01",
        "metric": "temperature",
        "value": 45.5,
        "message": "exceeded threshold (40.0 °C)",
        "threshold": {"type": "high", "value": 40.0, "unit": "°C", "label": "Temperature"},
        "timestamp": "2025-04-21T10:30:45.123Z"
    }
    
    # Create alert
    alerts.upsert_alert(alert_data)
    
    # Clear it
    cleared_alert = alerts.clear_alert(alert_id)
    assert cleared_alert["status"] == "cleared"
    assert cleared_alert["cleared_at"] is not None
    
    # Verify it's cleared
    alert = alerts.get_alert(alert_id)
    assert alert["status"] == "cleared"
    assert alert["cleared_at"] is not None
    
    # Should not appear in active alerts
    active_alerts = alerts.list_active_alerts()
    active_ids = [a["alert_id"] for a in active_alerts]
    assert alert_id not in active_ids


def test_get_alert_returns_none_for_nonexistent():
    alert = alerts.get_alert("nonexistent-alert-id")
    assert alert is None


def test_clear_alert_returns_none_for_nonexistent():
    result = alerts.clear_alert("nonexistent-alert-id")
    assert result is None


def test_newest_records_come_first_and_stop_at_the_limit():
    from db import database

    ids = [f"newest-{i}" for i in range(5)]
    for data_id in ids:
        database.insert_record(data_id, "S-NEW", "N-NEW", "raw/x.json", {"temperature": 1.0})
    newest = [r["data_id"] for r in database.list_records(limit=3)]
    assert newest == ids[:1:-1]


def test_a_cleared_alert_leaves_the_index():
    from db import alerts

    alerts.upsert_alert({"alert_id": "index-1", "sensor_id": "S", "metric": "temperature", "value": 1})
    assert "index-1" in [a["alert_id"] for a in alerts.list_active_alerts()]
    assert alerts.clear_alert("index-1")["status"] == "cleared"
    assert "index-1" not in [a["alert_id"] for a in alerts.list_active_alerts()]


def test_a_table_from_an_earlier_version_gets_the_index():
    import boto3
    from boto3.dynamodb.conditions import Attr

    from db.database import _build_boto_kwargs
    from db.newest import create_table, query_newest

    resource = boto3.resource("dynamodb", **_build_boto_kwargs())
    table = resource.create_table(
        TableName="old",
        KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST",
    )
    for i, status in enumerate(["active", "cleared", "active"]):
        table.put_item(Item={"id": str(i), "timestamp": f"2026-01-0{i + 1}", "status": status})
    for _ in range(2):      # the second start changes nothing
        create_table(resource, "old", "id", "active", only=Attr("status").eq("active"))
        assert [item["id"] for item in query_newest(table, "active", 10)] == ["2", "0"]
