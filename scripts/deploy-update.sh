#!/usr/bin/env bash
# Quick update script for Ubuntu server after git pull.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "==> Pulling latest..."
git pull --ff-only

echo "==> Rebuilding and restarting..."
docker compose -f docker-compose.prod.yml up -d --build

echo "==> Health check..."
sleep 5
curl -sf http://localhost:8000/health | head -c 200
echo ""
echo "Done. UI: http://$(hostname -I | awk '{print $1}'):8000/"
