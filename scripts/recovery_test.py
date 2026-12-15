"""Break a running compose stack on purpose and check that no accepted reading is lost. Takes about three minutes.

    python scripts/recovery_test.py

1. Worker outage     readings sent meanwhile wait in the queue, the WorkerDown alert fires, all are processed later
2. Database outage   jobs are retried with back-off, end in the dead-letter queue, and a replay completes them
3. Broker outage     the API reports not-ready, and recovers by itself
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
import uuid

from smoke_test import Client, read_env_file

ENV = read_env_file()
call = Client(f"http://127.0.0.1:{ENV.get('HTTP_PORT', '8080')}", ENV.get("DEVICE_API_KEY", ""))
failures: list[str] = []


def compose(*args: str) -> str:
    result = subprocess.run(["docker", "compose", *args], capture_output=True, text=True, check=True)  # noqa: S603, S607
    return result.stdout


def check(name: str, passed: bool, detail="") -> None:
    print(f"{'ok  ' if passed else 'FAIL'}  {name}{'' if passed else f'  ({detail})'}", flush=True)
    if not passed:
        failures.append(name)


def wait(condition, timeout: float, step: float = 1.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if condition():
                return True
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(step)
    return False


def send(count: int) -> list[str]:
    sensor = f"RECOVERY-{uuid.uuid4().hex[:6].upper()}"
    ids = []
    for i in range(count):
        status, body = call("POST", "/api/data", {"node_id": "TEST", "sensor_id": sensor, "metrics": {"reading": i}})
        if status == 202:
            ids.append(json.loads(body)["data_id"])
    return ids


def statuses(ids: list[str]) -> list[str]:
    return [json.loads(call("GET", f"/api/summary?id={i}")[1]).get("status") for i in ids]


def firing(alert: str) -> bool:
    query = f"http://127.0.0.1:9090/api/v1/query?query=ALERTS{{alertname=%22{alert}%22,alertstate=%22firing%22}}"
    script = f"wget -qO- '{query}'"
    return bool(json.loads(compose("exec", "-T", "prometheus", "sh", "-c", script))["data"]["result"])


def ready() -> bool:
    return call("GET", "/api/health/ready")[0] == 200


def main() -> int:
    monitoring = "prometheus" in compose("ps", "--services")
    print("1. worker outage")
    compose("kill", "worker")
    ids = send(30)
    check("30 readings accepted without a worker", len(ids) == 30, len(ids))
    if monitoring:
        check("the WorkerDown alert fires", wait(lambda: firing("WorkerDown"), 120, 3))
    compose("start", "worker")
    check("all 30 processed after the restart", wait(lambda: statuses(ids) == ["done"] * 30, 60), statuses(ids))

    print("2. database outage")

    def queued(name: str) -> int:
        rows = compose("exec", "-T", "rabbitmq", "rabbitmqctl", "-q", "list_queues", "name", "messages").split("\n")
        return next((int(r.split("\t")[1]) for r in rows if r.startswith(f"{name}\t")), 0)

    # Only the two jobs below may be in the queues. The simulated boards would add theirs: those could be counted in
    # place of these two, and every one of them needs its own retries.
    simulator = "simulator" in compose("ps", "--services")
    if simulator:
        compose("pause", "simulator")
    wait(lambda: queued("iot-jobs") == queued("iot-jobs-retry") == 0, 60)
    parked_before = queued("iot-jobs-dlq")
    compose("pause", "worker")
    ids = send(2)
    compose("pause", "dynamodb")
    compose("unpause", "worker")

    started = time.monotonic()
    status, _ = call("POST", "/api/data", {"node_id": "TEST", "sensor_id": "X", "metrics": {"reading": 1}})
    elapsed = time.monotonic() - started
    check("the API answers with an error instead of hanging", status == 500 and elapsed < 15,
          f"{status} after {elapsed:.0f}s")
    parked = wait(lambda: queued("iot-jobs-dlq") - parked_before == len(ids), 150, 3)
    compose("unpause", "dynamodb")
    check("the failed jobs are kept in the dead-letter queue", parked, queued("iot-jobs-dlq"))
    print("      " + compose("exec", "-T", "worker", "python", "scripts/replay_dlq.py").strip().split("\n")[-1])
    check("the replay completes them", wait(lambda: statuses(ids) == ["done"] * len(ids), 60), statuses(ids))

    if simulator:
        compose("unpause", "simulator")

    print("3. broker outage")
    compose("stop", "rabbitmq")
    check("the API reports not-ready", wait(lambda: not ready(), 20))
    compose("start", "rabbitmq")
    check("the API is ready again by itself", wait(ready, 90))
    ids = send(5)
    check("new readings are processed", wait(lambda: len(ids) == 5 and statuses(ids) == ["done"] * 5, 60), ids)

    print(f"\n{len(failures)} check(s) failed" if failures else "\nAll checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
