ARG PYTHON_IMAGE=python:3.12-slim
FROM ${PYTHON_IMAGE} AS build
RUN python3 -m venv /opt/venv
COPY worker/requirements.txt /tmp/requirements.txt
RUN /opt/venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt

FROM ${PYTHON_IMAGE}
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
COPY shared shared
COPY db db
COPY backend backend
COPY worker worker
COPY scripts/replay_dlq.py scripts/replay_dlq.py
USER 10001
EXPOSE 9100
# Healthy means connected to the queue, not just running
HEALTHCHECK --interval=10s --timeout=4s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import urllib.request as u; assert b'iot_worker_connected 1.0' in u.urlopen('http://127.0.0.1:9100/metrics', timeout=3).read()"]
CMD ["python", "worker/worker.py"]
