# Live rollout runbooks

Rehearsed deploy → health check → rollback procedures for `homebrew-nal-web`.
Follow this order for any live rollout: offline checks, backup/snapshot,
deploy, health check, and only then consider the change rolled out.

## Standalone Docker Compose

**Owner path**: `Dockerfile` and `docker-compose.yml` (container
`homebrew-nal-web`, persistent SQLite volume `homebrew_nal_data` mounted at
`/app/data`).

### Deploy

```sh
# 1. Offline: verify repo checks, tests, and standalone Next.js build
scripts/verify --all

# 2. Preserve the current runnable image before rebuilding
docker image inspect homebrew-nal-web:latest >/dev/null 2>&1 \
  && docker tag homebrew-nal-web:latest homebrew-nal-web:previous

# 3. Back up the SQLite volume before schema or data-layer changes
docker run --rm \
  -v homebrew_nal_data:/data:ro \
  -v "$(pwd)/backups:/backup" \
  alpine tar czf "/backup/homebrew_nal_data-$(date +%Y%m%d-%H%M%S).tar.gz" -C /data .

# 4. Build and recreate the container
docker compose build
docker compose up -d
```

### Health check

```sh
# Container is running and healthy (not Restarting)
docker ps --filter name=homebrew-nal-web --format '{{.Status}}'

# Health endpoint reports ok
docker exec homebrew-nal-web wget -qO- 'http://127.0.0.1:10245/api/health' \
  | grep -q '"status":"ok"' && echo HEALTHY
```

### Rollback

```sh
# 1. Stop the failing container
docker compose stop homebrew-nal-web

# 2. Restore the previous image tag
docker tag homebrew-nal-web:previous homebrew-nal-web:latest

# 3. If schema/data changed, restore the exact SQLite backup archive
#    into a clean homebrew_nal_data volume before starting.

# 4. Start the previous image without rebuilding and re-run the health check
docker compose up -d --no-build
```

## NAL Production Stack (Reverse Proxy + Shared PostgreSQL)

In the NAL lab, the service is orchestrated from the `NAL` repository at
`services/homebrew-nal/compose.yml` behind Nginx Proxy Manager and
Cloudflare Tunnel with shared PostgreSQL (`db_network`).

### Deploy

1. Run offline checks in `homebrew-nal-web`: `scripts/verify --all`.
2. Tag the existing `homebrew-nal-web:latest` image as
   `homebrew-nal-web:previous` on the target host.
3. For schema or database-layer changes, take a verified database backup
   before rollout (see `NAL/agent/rollouts.md` and `NAL/batch/README.md`).
4. Build the new `homebrew-nal-web:latest` image on the target host and
   recreate the service via NAL's `./manage-service restart homebrew-nal`.

### Health check

```sh
# Internal container health check
docker exec homebrew-nal-web wget -qO- 'http://127.0.0.1:10245/api/health' \
  | grep -q '"status":"ok"' && echo HEALTHY

# External endpoint check
curl -fsS https://homebrew-nal.jaewook.dev/api/health | grep -q '"status":"ok"' && echo HEALTHY
```

### Rollback

1. Restore `homebrew-nal-web:previous` as `homebrew-nal-web:latest`.
2. Restore the database backup if the release changed persistent data or
   schema.
3. Run `./manage-service restart homebrew-nal` in `NAL` and re-verify both
   health checks above.
