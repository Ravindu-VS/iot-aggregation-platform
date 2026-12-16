# Test evidence

Recorded on 15 December 2026 in a Linux workspace without access to Docker Hub. Stand-ins there: locally built base
images, RabbitMQ 3.12 in place of 4.1, and moto (an AWS emulator) in place of DynamoDB Local and the S3 server, which was
MinIO at the time (now SeaweedFS). Grafana could
not be downloaded, so its queries were run directly against Prometheus and Loki. CI repeats all of this with the
official images.

| File | What it shows |
|---|---|
| [compose.txt](compose.txt) | Service health, smoke test, dashboard queries, outage tests |
| [kubernetes.txt](kubernetes.txt) | k3s: 1,024 of 1,024 readings accepted and processed during pod deletions and a full rollout |

**With the official images:** [pipeline run 7](https://github.com/Ravindu-VS/iot-aggregation-platform/actions/runs/49702274796)
on GitHub, 16 December 2026, passed every stage: smoke test, stored raw readings, Grafana, HTTPS, the three outages, image
scan, deployment to Kubernetes (kind).

Not tested: the AWS deployment (template linted only) and the firmware on real boards.
