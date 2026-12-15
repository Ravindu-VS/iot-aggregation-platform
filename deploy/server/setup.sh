#!/usr/bin/env bash
# Puts the platform on one Ubuntu server (EC2, any VM, or on-premises) behind HTTPS. Safe to run again.
#
#   git clone <this repository> && cd iot-aggregation-platform
#   sudo bash deploy/server/setup.sh iot.example.com
#
# Before: point the domain's DNS at this server, and open ports 22, 80 and 443 only.
set -euo pipefail

domain="${1:?usage: sudo bash deploy/server/setup.sh <domain>}"
cd "$(dirname "$0")/../.."

if [ "$(id -u)" -ne 0 ]; then echo "Run with sudo." >&2; exit 1; fi

if ! docker compose version > /dev/null 2>&1; then
  echo "== Installing Docker"
  apt-get update -q
  apt-get install -y -q docker.io docker-compose-v2
  systemctl enable --now docker
fi

if [ ! -f .env ]; then
  echo "== Creating .env with new passwords"
  umask 077
  while IFS= read -r line; do
    case "$line" in
      *=CHANGE_ME) echo "${line%CHANGE_ME}$(openssl rand -hex 16)" ;;
      COMPOSE_PROFILES=*) echo "COMPOSE_PROFILES=monitoring,https" ;;   # real boards: no simulator
      DOMAIN=*) echo "DOMAIN=$domain" ;;
      *) echo "$line" ;;
    esac
  done < .env.example > .env
fi

echo "== Starting"
docker compose up -d --build --wait --wait-timeout 300

echo
echo "Dashboard:  https://$domain"
echo "Boards:     CLOUD_API_BASE_URL is https://$domain/api, DEVICE_API_KEY is in $(pwd)/.env"
echo "Grafana:    from your computer: ssh -L 3000:localhost:3000 <user>@$domain, then http://localhost:3000"
