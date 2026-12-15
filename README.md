# IoT Data Aggregation Platform

ESP8266 boards send temperature, humidity, pressure and ethanol readings. The platform stores them, computes summaries
in the background, raises threshold alerts and shows everything on a live dashboard. It runs with one command on a
laptop, on one server with HTTPS, on Kubernetes, or serverless on AWS.

![Dashboard](docs/dashboard.png)

```
 ESP8266 ──POST /api/data──> nginx ──> API (Flask) ──job──> RabbitMQ ──> worker ──> DynamoDB: summary, alerts
                               │            │                  │  ▲
 browser <── dashboard ────────┘            │                  │  └── retry queue (2, 4, 8 s)
                                            │                  └────> dead-letter queue, after four attempts
                                            └──> MinIO: raw reading

 Prometheus + Alertmanager <── metrics ── API, worker, RabbitMQ          Grafana <── Prometheus, Loki
 Loki <── Alloy <── container logs (JSON)
```

## Run it

You need Docker Desktop, or Docker Engine with the Compose plugin.

**Windows:** double-click `start.bat`. It creates the passwords, builds, starts and prints the addresses.

**Linux, macOS:**
```
cp .env.example .env         # replace every CHANGE_ME, e.g. with: openssl rand -hex 16
docker compose up -d --build --wait
```

| | Address |
|---|---|
| Dashboard | http://localhost:8080 |
| Grafana | http://localhost:3000 (admin, `GRAFANA_ADMIN_PASSWORD` from `.env`) |
| Prometheus, Alertmanager | http://localhost:9090, http://localhost:9093 |
| RabbitMQ, MinIO | http://localhost:15672, http://localhost:9001 |

Two simulated boards send data, so the dashboard is live at once. With real boards, remove `simulator` from
`COMPOSE_PROFILES` in `.env`.

### Real boards

1. In `.env`, set `BIND_ADDR=0.0.0.0` and run `docker compose up -d`. Allow port 8080 in the firewall.
2. Create `esp8266_sensor_nodes/cloud_endpoint.h`:
   ```cpp
   #define CLOUD_API_BASE_URL "http://<this computer's IP>:8080/api"
   #define DEVICE_API_KEY "<DEVICE_API_KEY from .env>"
   ```
3. Set the Wi-Fi name and password in the sketch and flash it.

## API

Through nginx every path starts with `/api`.

| | |
|---|---|
| `POST /data` | Store a reading; answers `202` and a `data_id`. Needs `X-API-Key` when a key is set |
| `GET /summary?id=` | One reading with its status and summary |
| `GET /list?limit=` | Newest readings first, 1000 by default |
| `GET /alerts`, `DELETE /alerts/<id>` | Active alerts; clear one |
| `GET /health/live`, `GET /health/ready` | Process is up; database and queue answer |
| `GET /metrics` | Prometheus metrics, internal network only |

```json
{"node_id": "NODE_TH", "sensor_id": "SENSOR-TH-01", "metrics": {"temperature": 27.3, "humidity": 64.1}}
```

## DevOps

| Area | What is here |
|---|---|
| Containers | Three images, multi-stage, non-root, read-only file system, health checks |
| CI/CD | [ci.yml](.github/workflows/ci.yml): lint, tests, secret and vulnerability scans, build, the full stack end to end, outage tests, Kubernetes deployment, then images to GHCR |
| Monitoring | Prometheus with 9 alerts, a Grafana dashboard, JSON logs in Loki |
| Kubernetes | Kustomize: probes, autoscaling, disruption budgets, network policies, ingress |
| Server | [setup.sh](deploy/server/setup.sh): one command to HTTPS on an Ubuntu machine |
| AWS | [SAM template](deploy/aws/template.yaml): API Gateway, Lambda, SQS with a dead-letter queue, DynamoDB, S3; [manual deployment](.github/workflows/deploy-aws.yml) without stored AWS keys |
| Operations | [Runbook](docs/OPERATIONS.md) · [Security](docs/SECURITY.md) · [test evidence](docs/evidence/) |

**Kubernetes**
```
cp deploy/kubernetes/overlays/local/secrets.env.example deploy/kubernetes/overlays/local/secrets.env   # edit it
kubectl apply -k deploy/kubernetes/overlays/local        # then open http://iot.local
```

**One server with HTTPS** (EC2, any Ubuntu VM, or on-premises)
```
sudo bash deploy/server/setup.sh iot.example.com
```
Installs Docker, creates the passwords, and starts everything behind Caddy, which gets and renews the certificate. The
DNS name must already point at the server, with ports 80 and 443 open. [amplify.yml](amplify.yml) can host the dashboard
on AWS Amplify instead.

**AWS serverless** (AWS CLI, SAM CLI and Python 3.12; creates billable resources)
```
powershell -ExecutionPolicy Bypass -File scripts/deploy_cloud.ps1 -DeviceApiKey <16 characters or more>
```

## Develop

```
python -m venv .venv && .venv/Scripts/activate      # Linux, macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
pytest          # no Docker or AWS needed; set RABBITMQ_URL to include the queue tests
ruff check .
```

## Known limits

- `GET /list` scans the whole table. That is fine for thousands of readings; a long-running site needs an index by time
  and a retention period.
- Each reading is summarised on its own. Averages over time are computed in the browser from the listed readings.
- DynamoDB Local, MinIO and RabbitMQ run as single instances in Docker and Kubernetes.

## Team

Built as a Distributed Systems team project: [original repository](https://github.com/janithjay/iot-aggregation). This
version also takes the dashboard tiles, time charts, CSV export and server deployment from Ravindu's own copy.

| | |
|---|---|
| Janith Jayashan | Lead, worker, integration, AWS deployment |
| Randeepa Ariyawansa | Backend |
| Hiruni | API |
| Gimhani | Database |
| Ravindu Vinusha Rathnayaka | Frontend, server deployment; later the DevOps layer and fixes in this version |
