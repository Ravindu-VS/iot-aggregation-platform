"""Run every dashboard query against the running Prometheus and Loki, so a renamed metric cannot leave a panel empty."""
from __future__ import annotations

import json
import subprocess
import sys
import urllib.parse
from pathlib import Path

DASHBOARDS = Path(__file__).resolve().parents[1] / "monitoring" / "grafana" / "dashboards"
# Panels that are rightly empty while nothing is wrong
MAY_BE_EMPTY = {"Warnings and errors", "Threshold alerts raised"}


def query(source: str, expression: str) -> list:
    """Ask through the Prometheus container, which shares a network with Loki; neither API is open to the host."""
    if source == "loki":
        url = "http://loki:3100/loki/api/v1/query_range?since=1h&query=" + urllib.parse.quote(expression)
    else:
        url = "http://127.0.0.1:9090/api/v1/query?query=" + urllib.parse.quote(expression)
    command = ["docker", "compose", "exec", "-T", "prometheus", "wget", "-qO-", url]
    output = subprocess.run(command, capture_output=True, text=True, check=True, encoding="utf-8").stdout  # noqa: S603
    return json.loads(output)["data"]["result"]


def main() -> int:
    failed = 0
    for path in sorted(DASHBOARDS.glob("*.json")):
        for panel in json.loads(path.read_text(encoding="utf-8"))["panels"]:
            for target in panel.get("targets", []):
                try:
                    series = len(query(panel["datasource"]["type"], target["expr"]))
                except subprocess.CalledProcessError as error:
                    series, problem = 0, error.stderr.strip() or "query failed"
                else:
                    problem = "" if series or panel["title"] in MAY_BE_EMPTY else "no data"
                failed += bool(problem)
                print(f"{'FAIL' if problem else 'ok  '}  {panel['title']}: {problem or f'{series} series'}")
    print(f"\n{failed} quer(ies) failed" if failed else "\nEvery dashboard query works")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
