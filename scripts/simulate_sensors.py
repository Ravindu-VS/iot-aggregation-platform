"""Simulated ESP8266 boards: the same JSON as the firmware in esp8266_sensor_nodes/, for a demo without hardware.

Runs as the "simulator" profile in docker compose. Every few minutes the temperature passes 40 °C, so an alert shows.
"""
from __future__ import annotations

import json
import math
import os
import random
import time
import urllib.request

API_URL = os.getenv("API_URL", "http://api:5000/data")
INTERVAL_SECONDS = float(os.getenv("INTERVAL_SECONDS", "5"))


def readings(t: float) -> list[dict]:
    noise = random.gauss  # noqa: S311 - simulation, not cryptography
    warm_spell = 14 * max(0.0, math.sin(t / 60)) ** 8
    return [
        {"node_id": "NODE_TH", "sensor_id": "SIM-TH-01", "metrics": {
            "temperature": round(29 + 2 * math.sin(t / 300) + warm_spell + noise(0, 0.2), 2),
            "humidity": round(62 + 5 * math.sin(t / 400 + 1) + noise(0, 0.5), 2)}},
        {"node_id": "NODE_PA", "sensor_id": "SIM-PA-01", "metrics": {
            "pressure": round(1011 + 3 * math.sin(t / 900) + noise(0, 0.3), 2),
            "ethanol": round(max(0.0, 12 + 4 * math.sin(t / 200) + noise(0, 0.8)), 2)}},
    ]


def main() -> None:
    headers = {"Content-Type": "application/json", "X-API-Key": os.getenv("DEVICE_API_KEY", "")}
    while True:
        for reading in readings(time.time()):
            request = urllib.request.Request(API_URL, json.dumps(reading).encode(), headers)  # noqa: S310
            try:
                urllib.request.urlopen(request, timeout=10).close()  # noqa: S310
            except OSError as error:
                print(f"{reading['sensor_id']}: {error}", flush=True)
        time.sleep(INTERVAL_SECONDS)


if __name__ == "__main__":
    main()
