"""End-to-end check of a running stack, through the public entry point. Standard library only.

    python scripts/smoke_test.py                                  # reads DEVICE_API_KEY and HTTP_PORT from .env
    python scripts/smoke_test.py --url http://iot.local --key ...
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path


def read_env_file() -> dict:
    path = Path(__file__).resolve().parents[1] / ".env"
    if not path.exists():
        return {}
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))


class Client:
    def __init__(self, base: str, key: str):
        self.base, self.key = base.rstrip("/"), key

    def __call__(self, method: str, path: str, body=None, key=None):
        headers = {"Content-Type": "application/json"}
        if key is None:
            key = self.key
        if key:
            headers["X-API-Key"] = key
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)  # noqa: S310
        try:
            with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()


def main() -> int:
    env = read_env_file()
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default=f"http://127.0.0.1:{env.get('HTTP_PORT', '8080')}")
    parser.add_argument("--key", default=env.get("DEVICE_API_KEY", ""))
    args = parser.parse_args()
    call = Client(args.url, args.key)
    sensor = f"SMOKE-{uuid.uuid4().hex[:8].upper()}"
    failures = []

    def check(name: str, passed: bool, detail="") -> None:
        print(f"{'ok  ' if passed else 'FAIL'}  {name}{'' if passed else f'  ({detail})'}")
        if not passed:
            failures.append(name)

    def wait_for_summary(data_id: str) -> dict:
        record = {}
        for _ in range(40):
            record = json.loads(call("GET", f"/api/summary?id={data_id}")[1])
            if record.get("status") in ("done", "failed"):
                break
            time.sleep(0.5)
        return record

    status, page = call("GET", "/")
    check("dashboard is served", status == 200 and b"app.js" in page, status)
    status, body = call("GET", "/api/health/ready")
    check("API is ready", status == 200, body)
    check("metrics are not public", call("GET", "/api/metrics")[0] == 404)
    check("bad input is refused", call("POST", "/api/data", {"sensor_id": "<b>"})[0] == 400)
    if args.key:
        check("a wrong device key is refused", call("POST", "/api/data", {}, key="wrong")[0] == 401)

    reading = {"node_id": "SMOKE", "sensor_id": sensor, "metrics": {"temperature": 45.5, "humidity": 50}}
    status, body = call("POST", "/api/data", reading)
    check("a reading is accepted", status == 202, body)
    if status == 202:
        record = wait_for_summary(json.loads(body)["data_id"])
        check("the worker processed it", record.get("status") == "done", record)
        check("the summary is right", record.get("summary", {}).get("temperature", {}).get("latest") == 45.5, record)

        alerts = [a for a in json.loads(call("GET", "/api/alerts")[1])["data"] if a["sensor_id"] == sensor]
        check("45.5 °C raised one alert", len(alerts) == 1, alerts)
        if alerts:
            check("the alert can be cleared", call("DELETE", f"/api/alerts/{alerts[0]['alert_id']}")[0] == 200)

    status, body = call("POST", "/api/data", {"node_id": "SMOKE", "sensor_id": sensor, "values": [20, 21, 25]})
    if status == 202:
        record = wait_for_summary(json.loads(body)["data_id"])
        check("a value list gets statistics", record.get("summary", {}).get("avg") == 22, record)
    else:
        check("a value list is accepted", False, body)

    print(f"\n{len(failures)} check(s) failed" if failures else "\nAll checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
