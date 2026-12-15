# DynamoDB tables

All three use on-demand capacity and a single string partition key. Names come from the environment (`shared/config.py`).

| Table | Key | Written by | Contents |
|---|---|---|---|
| `iot_data` | `data_id` (UUID) | API, worker | `sensor_id`, `node_id`, `object_key`, `metrics`, `status`, `summary`, `timestamp` |
| `iot_alerts` | `alert_id` = `<data_id>:<metric>` | worker, API (clear) | `value`, `threshold`, `message`, `status` (`active`, `cleared`), `timestamp`, `cleared_at` |
| `iot_alert_states` | `state_id` = `<sensor_id>:<metric>` | worker | `status` (`normal`, `breached`), so one breach raises one alert |

`iot_data.status` goes `pending` → `processing` → `done`, or `failed` once every attempt is used up.
