# Runs as uid 101 on port 8080. The nginx entrypoint fills in nginx.conf.template from the environment:
# API_UPSTREAM is the API address, and the resolver comes from /etc/resolv.conf, so the same image works in Docker
# Compose and Kubernetes.
ARG NGINX_IMAGE=nginxinc/nginx-unprivileged:1.30-alpine-slim
FROM ${NGINX_IMAGE}
ENV NGINX_ENTRYPOINT_LOCAL_RESOLVERS=1 API_UPSTREAM=http://api:5000
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY index.html styles.css app.js config.js favicon.svg /usr/share/nginx/html/
COPY vendor /usr/share/nginx/html/vendor/
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --retries=3 CMD ["wget", "-qO", "/dev/null", "http://127.0.0.1:8080/healthz"]
