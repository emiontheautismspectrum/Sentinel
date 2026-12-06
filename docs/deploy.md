# Deploying Terraxis to a VPS

One Docker Compose stack: PostgreSQL/PostGIS, Redis, Go API, ML worker, Nginx (serves the built web app, `/api/`,
`/layers/`) with HTTPS from Let's Encrypt (Certbot). Optional monitoring profile.

## Server

- Linux (Ubuntu 22.04/24.04), 2 vCPU, **4 GB RAM** (8 GB if you will run real Copernicus analyses), 40 GB disk
  (images ~3 GB, `outputs/challenge4` ~80 MB, `data/` grows with analyses and the Sentinel cache).
- A domain whose A records (`@` and `www`) point to the server (needed for Let's Encrypt; this project uses `terraxis.ink`).
- Firewall: only 22, 80, 443. `ufw allow OpenSSH && ufw allow 80,443/tcp && ufw enable`.
- Docker Engine + Compose v2.24 or newer (`docker compose version`).

## First deploy

```bash
git clone <repo> /opt/uzspace && cd /opt/uzspace
cp deploy/.env.example deploy/.env
$EDITOR deploy/.env     # strong POSTGRES_PASSWORD, API_TOKEN, GRAFANA_PASSWORD;
                        # OPENEO_*/FIRMS_MAP_KEY only if you want live Copernicus analyses
docker compose -p uzspace -f deploy/docker-compose.yml up -d --build
```

Always use the same project name (`-p uzspace`): the database lives in the `uzspace_pgdata` volume and a different
project name would start with an empty one. `deploy/.env` is git-ignored: never commit it.

Check: `curl https://your.domain/api/health`, open `https://your.domain/` -> Monitoring -> Districts.

Without Copernicus credentials the site still serves the pre-computed demo areas and both Challenge 4 districts; new
`copernicus` analyses fail with an authorization error (also monitors, which schedule `copernicus` jobs). Do not create
short-interval monitors without credentials.

## Monitoring

```bash
docker compose -p uzspace -f deploy/docker-compose.yml --profile monitoring up -d
ssh -L 3000:localhost:3000 -L 9090:localhost:9090 user@server     # Grafana :3000 (admin / GRAFANA_PASSWORD), Prometheus :9090
```

Prometheus scrapes the API (`/api/metrics`, internal only), node-exporter and cAdvisor, and ships 6 alert rules (API
down, job stuck, queue not moving, no districts, disk, container restarts). If `API_TOKEN` is set, write it to
`deploy/monitoring/api_token` and uncomment the `authorization` block in `deploy/monitoring/prometheus.yml`. Prometheus
has no notifier configured: add Alertmanager or use an external uptime check (UptimeRobot, healthchecks.io) on
`https://your.domain/api/health`, `/` and one layer, e.g. `/layers/challenge4/zaamin/layers/rgb_2025.png`.
Container logs are rotated (3 x 10 MB each): `docker compose -p uzspace logs -f api worker`.

## Backups and restore

```bash
scripts/backup.sh -p uzspace        # pg_dump + data/results -> backups/<timestamp>/, keeps 7, verifies the dump is readable
scripts/restore.sh backups/<timestamp> -p uzspace      # DESTRUCTIVE, asks for confirmation
```

Cron: `0 3 * * * cd /opt/uzspace && scripts/backup.sh -p uzspace >> backups/backup.log 2>&1`. Copy `backups/` off the
server. Restore was tested on a throw-away stack; test it on yours once after setup.

## Update and rollback

```bash
git pull && docker compose -p uzspace -f deploy/docker-compose.yml up -d --build
git checkout <previous-tag> && docker compose ... up -d --build      # rollback; data volumes are untouched
```

New Challenge 4 results: put the folders in `outputs/challenge4/` and `docker compose ... restart api`. The importer
keeps already imported districts when the folder is empty or any folder fails validation (it logs
`district prune skipped`); a district is removed only when other folders load cleanly without it.

## Security notes

- `API_TOKEN` is one static secret, not per-user auth. Nginx injects it, so the browser never holds it; `/layers/` stays
  public (it only serves map images and downloads).
- Rotate the Copernicus OAuth client and the FIRMS key after the hackathon.
- `deploy/docker-compose.override.yml` (host-network worker for restrictive networks) is local-only and untracked.

## Domain and HTTPS (Nginx + Certbot)

The web container serves HTTP on 80 and, once a certificate exists, HTTPS on 443 (`deploy/nginx/`). Until a certificate
exists `90-ssl-guard.sh` removes the HTTPS server so nginx still starts; the site stays reachable by IP over HTTP.

1. DNS: `A @` and `A www` -> the server IP. In the cloud console allow inbound TCP 80 and 443.
2. Issue the certificate (once DNS resolves):
   ```bash
   mkdir -p certbot/www certbot/conf
   docker compose -p uzspace -f deploy/docker-compose.yml --profile certbot run --rm certbot certonly \
     --webroot -w /var/www/certbot -d terraxis.ink -d www.terraxis.ink --agree-tos -m you@example.com --no-eff-email
   docker compose -p uzspace -f deploy/docker-compose.yml up -d --no-build --force-recreate nginx
   ```
3. Renewal (cron, twice a day): `docker compose -p uzspace -f deploy/docker-compose.yml --profile certbot run --rm certbot renew --webroot -w /var/www/certbot && docker compose -p uzspace -f deploy/docker-compose.yml exec -T nginx nginx -s reload`.
4. `certbot/` holds private keys: it is git-ignored. Rollback: `docker tag uzspace-nginx:prev uzspace-nginx:latest` and recreate nginx.

## Copernicus blocked from the server

Some hosts (Yandex Cloud ru-central1) cannot reach `openeo.dataspace.copernicus.eu`: live analyses fail with
"Cannot reach the openEO backend". Workaround: run an HTTP proxy on a machine that can, forward it with
`ssh -N -R 172.17.0.1:3128:127.0.0.1:3128 user@server` (needs `GatewayPorts clientspecified` in sshd) and set
`COPERNICUS_PROXY=http://host.docker.internal:3128` in `deploy/.env`, then recreate the worker.
