# Runs as uid 101 on port 8080. The nginx entrypoint fills in nginx.conf.template from the environment:
# API_UPSTREAM is the API address, and the resolver comes from /etc/resolv.conf, so the same image works in Docker
# Compose and Kubernetes.
# The official image, not nginx-unprivileged: that one gets security fixes weeks later.
ARG NGINX_IMAGE=nginx:1.30.9-alpine-slim
FROM ${NGINX_IMAGE}
RUN apk upgrade --no-cache && rm -f /etc/nginx/conf.d/default.conf && chown 101:101 /etc/nginx/conf.d
COPY nginx.conf /etc/nginx/nginx.conf
ENV NGINX_ENTRYPOINT_LOCAL_RESOLVERS=1 API_UPSTREAM=http://api:5000
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY index.html styles.css app.js config.js favicon.svg /usr/share/nginx/html/
COPY vendor /usr/share/nginx/html/vendor/
USER 101
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --retries=3 CMD ["wget", "-qO", "/dev/null", "http://127.0.0.1:8080/healthz"]
