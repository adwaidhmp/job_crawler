# Deployment

One server with Docker Compose is enough. The files are `docker-compose.yml`, `backend/Dockerfile`, `frontend/Dockerfile` and `frontend/nginx.conf`. They were written on a machine without Docker and have not been built yet, so try them on a test server first.

| Service | Role |
| --- | --- |
| `web` | nginx: the web interface, and a proxy to the API |
| `api` | FastAPI |
| `worker` | Runs searches. Add more with `docker compose up -d --scale worker=3` |
| `beat` | The scheduler. Run exactly one |
| `migrate` | Updates the database tables, then exits |
| `db`, `redis` | PostgreSQL and Redis, reachable only by the other services |

## Steps

1. Copy the project to the server, then `cp backend/.env.example .env && chmod 600 .env`.
2. In `.env`, set:
   - `ENVIRONMENT=production` (the API then refuses to start with a weak secret)
   - `JWT_SECRET`, using the command shown in the file
   - `POSTGRES_PASSWORD`, letters and digits only, before the first start
   - `COOKIE_SECURE=true`
   - `PUBLIC_URL`, the https address of the site without a path, if you want to [use it from Claude](../README.md#use-it-from-claude)
   - any API keys you have
3. Run `docker compose up -d --build`, then check `curl http://localhost:8080/api/health`.
4. Put HTTPS in front of port 8080 with Caddy, nginx, Traefik or your host's load balancer. Turn off response buffering for `/api/search/*/progress`, or live progress arrives late. Block port 8080 from the internet.
5. With that extra proxy, set `TRUSTED_PROXY_COUNT: 2` for `api` in `docker-compose.yml`. It is how the API finds the visitor's real address for rate limits.
6. Create your account, then set `ALLOW_REGISTRATION=false` and run `docker compose up -d` if nobody else should join.

## Before opening it to the public

The app is built for private use. Some sources limit what you may do with their listings:

- **Remotive** forbids putting its listings behind a sign-up. Add `remotive` to `SOURCES_DISABLED` or ask Remotive.
- **Arbeitnow** requires an agreement for commercial use.
- **Remote OK, Himalayas, Jobicy and We Work Remotely** require attribution and links to the original listing. The app shows both; keep them.

Check each source's current terms, because they change.

## Updates and backups

```bash
docker compose exec -T db pg_dump -U jobhunter jobhunter | gzip > jobhunter-$(date +%F).sql.gz
git pull && docker compose up -d --build      # migrations run by themselves
```

Redis holds only the queue, cached responses and rate limits. It needs no backup.

## If something is wrong

| Symptom | Check |
| --- | --- |
| Searches stay on “queued” | `docker compose logs worker` |
| Scheduled searches do not start | `docker compose logs beat` |
| Progress appears all at once | Buffering in the outer proxy |
| You are signed out straight away | `COOKIE_SECURE=true` without HTTPS |
| Claude cannot connect | `curl https://YOUR-ADDRESS/.well-known/oauth-protected-resource/mcp` must return JSON with your address. If not, check `PUBLIC_URL`, and that the outer proxy or firewall lets this path and `/mcp` through |
| A source keeps failing | The Sources page shows the last error |
