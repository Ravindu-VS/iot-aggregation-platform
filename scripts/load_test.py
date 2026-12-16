"""Sends readings without a pause and checks that every accepted one is processed. Standard library only.

    python scripts/load_test.py --url http://localhost:8080 --key <DEVICE_API_KEY> --seconds 75

Break something while it runs: the exit code is 0 only if no request failed and no accepted reading is missing.
"""
from __future__ import annotations

import argparse
import json
import os
import threading
import time
import urllib.error
import urllib.request
from collections import Counter


def request(url: str, body: dict | None = None, key: str = "") -> dict:
    data = json.dumps(body).encode() if body else None
    headers = {"Content-Type": "application/json", "X-API-Key": key}
    with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=15) as response:  # noqa: S310
        return json.load(response)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", required=True)
    parser.add_argument("--api", default="/api", help="path of the API below --url")
    parser.add_argument("--key", default=os.getenv("DEVICE_API_KEY", ""))
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--senders", type=int, default=4)
    args = parser.parse_args()
    base = args.url.rstrip("/") + args.api
    accepted: list[str] = []
    failed: list[str] = []
    times: list[float] = []
    end = time.time() + args.seconds

    def send() -> None:
        while time.time() < end:
            start = time.time()
            try:
                body = {"node_id": "LOAD", "sensor_id": "LOAD-01", "metrics": {"temperature": 21.5}}
                accepted.append(request(f"{base}/data", body, args.key)["data_id"])
                times.append(time.time() - start)
            except (OSError, ValueError, KeyError) as error:
                failed.append(repr(error)[:150])
            time.sleep(0.1)

    senders = [threading.Thread(target=send) for _ in range(args.senders)]
    for thread in senders:
        thread.start()
    for thread in senders:
        thread.join()

    waiting, status = set(accepted), {}
    deadline = time.time() + 90
    while waiting and time.time() < deadline:
        for data_id in list(waiting):
            try:
                status[data_id] = request(f"{base}/summary?id={data_id}").get("status")
            except (OSError, ValueError) as error:
                status[data_id] = repr(error)[:60]
            if status[data_id] == "done":
                waiting.discard(data_id)
        time.sleep(1)

    times.sort()
    print(f"accepted {len(accepted)}, failed requests {len(failed)}, processed {len(accepted) - len(waiting)}")
    if times:
        median, p95 = (times[int(len(times) * share)] * 1000 for share in (0.5, 0.95))
        print(f"response time: median {median:.0f} ms, 95 % below {p95:.0f} ms")
    for text, count in Counter(failed).most_common(3):
        print(f"  {count} x {text}")
    if waiting:
        print("  not processed:", Counter(status[i] for i in waiting))
    return 1 if failed or waiting or not accepted else 0


if __name__ == "__main__":
    raise SystemExit(main())
