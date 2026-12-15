"""Gunicorn settings for the API container.

One process with threads: the API mostly waits on the network, and a single process keeps the Prometheus counters
in one place. Scale by adding containers (docker compose --scale, or the Kubernetes HPA).
"""
import os
import threading

bind = f"0.0.0.0:{os.getenv('API_PORT', '5000')}"
workers = 1
worker_class = "gthread"
threads = int(os.getenv("API_THREADS", "8"))
timeout = 30
graceful_timeout = 20
keepalive = 5
worker_tmp_dir = "/dev/shm"  # noqa: S108 - the root filesystem is read-only
accesslog = None  # the app writes one JSON line per request
errorlog = "-"
control_socket_disable = True  # not used, and there is no writable home directory for it


def post_worker_init(worker):
    from api.app import initialize

    # In the background, so /health/live answers while the storage services are still starting
    threading.Thread(target=initialize, name="init", daemon=True).start()
