# Deploying QA Agent (Ubuntu → AWS)

This guide covers cloning from GitHub on an Ubuntu server and running QA Agent in Docker for production (EC2, ECS, or any Linux host).

## Requirements

| Item | Minimum |
|------|---------|
| OS | Ubuntu 22.04+ (Jammy) |
| RAM | 4 GB (8 GB recommended for Playwright) |
| Disk | 20 GB free (reports/screenshots grow over time) |
| Docker | 24+ with Compose v2 |
| Ports | 8000 (or reverse-proxy to 443) |

The Docker image is based on `mcr.microsoft.com/playwright/python:v1.60.0-jammy` — browsers are included; no separate `playwright install` on the host.

---

## 1. Ubuntu server bootstrap

```bash
# Docker (official)
sudo apt-get update
sudo apt-get install -y ca-certificates curl git
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
sudo chmod a+r /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
  https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo $VERSION_CODENAME) stable" | \
  sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
sudo usermod -aG docker $USER
# log out and back in so docker runs without sudo
```

---

## 2. Clone and configure

```bash
git clone https://github.com/YOUR_ORG/QCbot.git
cd QCbot

cp .env.example .env
nano .env   # set QA_HEADLESS=true, GITHUB_TOKEN if needed
```

**Do not commit `.env`.** It is listed in `.gitignore`.

Optional — vendored axe-core for richer accessibility audits:

```bash
curl -L -o backend/vendor/axe.min.js \
  https://cdnjs.cloudflare.com/ajax/libs/axe-core/4.9.1/axe.min.js
```

---

## 3. Run with Docker (production)

```bash
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml logs -f qa-backend
```

Verify:

```bash
curl -s http://localhost:8000/health
curl -s http://localhost:8000/docs
```

Open the workspace UI at `http://YOUR_SERVER:8000/`.

### Update after `git pull`

```bash
cd QCbot
git pull
docker compose -f docker-compose.prod.yml up -d --build
```

---

## 4. AWS EC2 notes

1. **Security group** — allow inbound TCP 8000 from your IP/VPN, or only 443 if using a reverse proxy.
2. **Instance type** — `t3.medium` or larger for concurrent Playwright scans.
3. **Storage** — attach an EBS volume or use named Docker volumes (compose file already defines `qa-reports`, `qa-screenshots`, etc.).
4. **Reverse proxy (recommended)** — put Nginx or ALB + TLS in front:

```nginx
# /etc/nginx/sites-available/qcbot
server {
    listen 443 ssl;
    server_name qa.example.com;

    ssl_certificate     /etc/letsencrypt/live/qa.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/qa.example.com/privkey.pem;

    client_max_body_size 20M;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_read_timeout 300s;
    }
}
```

5. **WebSocket** — the workspace uses `WS /ws/scan/{id}`; ensure `Upgrade` and `Connection` headers are forwarded (see above).

---

## 5. Development vs production compose

| File | Use |
|------|-----|
| `docker-compose.yml` | Local dev — bind-mounts `./backend` for hot reload |
| `docker-compose.prod.yml` | Server/AWS — immutable image, named volumes, restart policy |

---

## 6. Rebuild frontend (optional)

The built UI is committed under `backend/static/workspace/`. To rebuild after UI changes:

```bash
cd frontend
npm ci
npm run build
cd ..
git add backend/static/workspace
```

On a server without Node, skip this step unless you ship UI updates.

---

## 7. Native run (without Docker)

```bash
sudo apt-get install -y python3.11-venv python3-pip
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
playwright install-deps chromium   # system libs on Ubuntu
cp .env.example .env
export $(grep -v '^#' .env | xargs)
uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

Use **systemd** or **supervisor** for persistence; Docker is preferred for Playwright dependency isolation.

---

## 8. Health & monitoring

- `GET /health` — liveness
- Logs: `docker compose -f docker-compose.prod.yml logs -f`
- Disk: prune old reports periodically (`backend/reports` volume)

---

## 9. GitHub checklist before first push

- [ ] `.env` not tracked (only `.env.example`)
- [ ] No `backend/reports/*.json` or screenshots in commits
- [ ] No `qa_agent.db` in commits
- [ ] `GITHUB_TOKEN` set only on server `.env`, never in repo
