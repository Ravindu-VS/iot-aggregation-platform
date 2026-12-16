# Test evidence

[Pipeline run 11](https://github.com/Ravindu-VS/iot-aggregation-platform/actions/runs/49754741384), 16 December 2026, with
the official images on GitHub's machines:

| Test | Result |
|---|---|
| Full stack, end-to-end smoke test, raw readings stored, every Grafana query, HTTPS | passed |
| Worker, database and broker stopped one after another | no accepted reading lost |
| Kubernetes (kind): an API pod and a worker pod deleted, then everything rolled out again, under constant load | 2,309 readings accepted, 0 failed requests, 2,309 processed; median response 17 ms, 95 % below 46 ms |
| `deploy/server/setup.sh` on an Ubuntu 24.04 machine without Docker, then a second time | passed, HTTPS certificate checked, passwords unchanged |
| AWS version: both functions in Amazon's Lambda image, tables, queues and bucket created from the deployment template in an emulator (run 13) | 943 readings accepted, 0 failed requests, 943 processed |
| Firmware of both sensor nodes compiled for the ESP8266 NodeMCU | passed |
| Image scan | no critical vulnerability that has a fix |

Every push repeats these tests.

[compose.txt](compose.txt) and [kubernetes.txt](kubernetes.txt) are full terminal logs of an earlier run, on 15 December 2026
in a workspace without access to Docker Hub. There, moto (an AWS emulator) stood in for DynamoDB Local and the S3 server.

Not tested: a deployment to a real AWS account, and the firmware on real boards.
