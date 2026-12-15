# Operations

## Everyday commands

| Task | Command |
|---|---|
| State of every service | `docker compose ps` |
| Follow the logs | `docker compose logs -f api worker` |
| Handle more load | `docker compose up -d --scale worker=3` (Prometheus finds the new ones) |
| Update to a published build | set `TAG=<git sha>` in `.env`, `docker compose pull`, `docker compose up -d --no-build` |
| Roll back | the same with the previous `TAG` |
| Stop, keep the data | `docker compose down` |
| Stop and delete the data | `docker compose down -v` |

## Alerts and what to do

| Alert | Meaning | First step |
|---|---|---|
| ApiDown | No API instance answers | `docker compose logs --tail 50 api` |
| WorkerDown | Readings are accepted but wait in the queue | `docker compose logs --tail 50 worker` |
| RabbitMQDown | The API cannot accept readings | `docker compose logs --tail 50 rabbitmq` |
| QueueBacklog | More than 500 readings wait | scale the worker |
| DeadLetteredJobs | Jobs failed all four attempts | see below |
| RawStorageFailing | Raw readings do not reach object storage; summaries still work | `docker compose logs --tail 50 seaweedfs` |
| ApiErrorRateHigh, ApiSlow | More than 5 % errors, or POST /data above 1 s | Grafana → Warnings and errors |
| NoSensorReadings | Nothing for five minutes | power and Wi-Fi of the boards |

Alerts show at http://localhost:9093. Nothing is sent until you add a receiver to `monitoring/alertmanager/alertmanager.yml`.

## Failed jobs

A job is tried four times, 2, 4 and 8 seconds apart, then moves to the queue `iot-jobs-dlq`. After fixing the cause:

```
docker compose exec worker python scripts/replay_dlq.py --dry-run    # list them with their error
docker compose exec worker python scripts/replay_dlq.py              # process them again
```

## Searching the logs

Grafana → Explore → Loki. One reading from start to end: `{service=~"api|worker"} | json | data_id="<id>"`.
One request: `{service="api"} | json | request_id="<the X-Request-ID response header>"`.

## Checks

| Script | What it proves |
|---|---|
| `python scripts/smoke_test.py` | A reading goes through the whole system and raises an alert |
| `python scripts/check_dashboards.py` | Every Grafana query returns data |
| `python scripts/recovery_test.py` | Worker, database and broker outages lose no accepted reading (three minutes, stops services) |

## Backup

The data is in the volumes `dynamodb-data`, `seaweedfs-data` and `rabbitmq-data`. Stop the stack first, so the files are consistent:

```
docker compose down
docker run --rm -v iot-platform_dynamodb-data:/d:ro -v "${PWD}/backups:/b" alpine tar czf /b/dynamodb.tgz -C /d .
```
