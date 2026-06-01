# Deployment Guide

## Prerequisites

| Tool | Minimum version | Purpose |
|---|---|---|
| Docker Desktop | 24 | Build and run containers |
| Docker Compose V2 | 2.20 | Multi-service orchestration |
| Python | 3.11 | Running tests / migrations locally |
| Node.js | 20 | Frontend builds |
| Git | 2.40 | Version control |

For **Railway** deployment: a Railway account and the [Railway CLI](https://docs.railway.app/develop/cli) (`npm install -g @railway/cli`).  
For **Render** deployment: a Render account and an API key from the Render dashboard.

---

## Local setup

### 1. Clone the repo

```bash
git clone https://github.com/your-org/ai-review.git
cd ai-review
```

### 2. Configure environment variables

```bash
cp backend/.env.example backend/.env.dev
```

Edit `backend/.env.dev` with your values. The `docker-compose.yml` already sets `DATABASE_URL`, `REDIS_URL`, and `OLLAMA_URL` for Docker — you only need to change settings like `SECRET_KEY` or `OLLAMA_MODEL`.

### 3. Start the stack

```bash
docker compose up --build
```

All services start in dependency order: `postgres` and `redis` become healthy, then `fastapi` starts, then `frontend`.

### 4. Run database migrations

On **first boot** (or after any schema change), apply Alembic migrations before starting the app:

```bash
# Apply all pending migrations
docker compose run --rm fastapi alembic upgrade head

# Verify the current revision
docker compose run --rm fastapi alembic current
```

> **Note:** In development, `app.main` calls `create_all()` on startup as a convenience — new tables are created automatically. In production, always run `alembic upgrade head` explicitly so every change is versioned and reversible.

### 4. Pull the LLM model (first run only)

```bash
docker compose exec ollama ollama pull codellama
```

To use a different model, set `OLLAMA_MODEL` in `backend/.env.dev` and re-pull:

```bash
# Smaller, faster
docker compose exec ollama ollama pull codegemma:7b

# Larger, more thorough
docker compose exec ollama ollama pull codellama:34b
```

### 5. Verify services

```bash
# Backend health
curl http://localhost:8000/health

# Frontend
open http://localhost:5173

# API docs
open http://localhost:8000/docs
```

---

## Development workflow

### Hot reload

Both services support live reload without rebuilding images:

- **Backend**: the `app/` directory is bind-mounted into the container; `--reload` restarts Uvicorn on any `.py` change
- **Frontend**: Vite HMR is active via the bind-mounted `src/` directory

### Running only specific services

```bash
# Start just postgres and redis (for local uvicorn outside Docker)
docker compose up postgres redis ollama

cd backend
uvicorn app.main:app --reload
```

### Rebuilding after dependency changes

```bash
# After editing requirements.txt
docker compose build fastapi

# After editing package.json
docker compose build frontend
```

### Accessing the database

```bash
# psql shell inside the postgres container
docker compose exec postgres psql -U reviewer -d reviews

# Or expose on a local port (already mapped to 5432 in docker-compose.yml)
psql "postgresql://reviewer:reviewer@localhost:5432/reviews"
```

### Running tests locally

```bash
cd backend
pip install -r requirements-dev.txt
pytest -v

# With coverage
pytest --cov=app --cov-report=term-missing
```

Tests use an in-memory SQLite database via `StaticPool`; no running services are needed.

---

## Deploying to Railway

Railway deploys directly from GitHub using your `Dockerfile`. Each service (`backend`, `frontend`, `postgres`, `redis`) maps to a separate Railway service.

### Step 1 — Create a Railway project

1. Go to [railway.app](https://railway.app) → **New Project**
2. Choose **Deploy from GitHub repo** → select your `ai-review` fork/clone

### Step 2 — Add backing services

In your Railway project, click **New Service** for each:

- **PostgreSQL** — Railway plugin (adds `DATABASE_URL` to your env automatically)
- **Redis** — Railway plugin (adds `REDIS_URL` automatically)

### Step 3 — Configure the backend service

In the Railway dashboard, select your backend service → **Settings → Build**:

| Setting | Value |
|---|---|
| Root directory | `backend` |
| Dockerfile path | `Dockerfile` |
| Start command | *(leave blank — uses Dockerfile CMD)* |

Under **Variables**, add:

```
ENVIRONMENT=production
SECRET_KEY=<generate with: python -c "import secrets; print(secrets.token_hex(32))">
OLLAMA_URL=<your Ollama host, e.g. https://ollama.yourdomain.com>
OLLAMA_MODEL=codellama
WORKERS=2
ALLOWED_ORIGINS=["https://your-frontend.up.railway.app"]
DEBUG=false
# Rate limiting — use Redis for distributed counters across workers
RATE_LIMIT_STORAGE_URI=redis://$REDIS_URL
# GitHub PR webhook (set the same secret in your repo webhook settings)
GITHUB_WEBHOOK_SECRET=<strong-random-value>
GITHUB_TOKEN=ghp_<your-token-with-repo-scope>
```

`DATABASE_URL` and `REDIS_URL` are injected automatically by the Railway plugins.

### Step 4 — Configure the frontend service

| Setting | Value |
|---|---|
| Root directory | `frontend` |
| Dockerfile path | `Dockerfile` |

Under **Variables**:

```
VITE_API_BASE_URL=   (leave empty — nginx proxies /api/ to backend)
```

Add a Railway [private network](https://docs.railway.app/reference/private-networking) reference so nginx can reach the backend:

In `frontend/nginx.conf`, the `proxy_pass` target uses the service name `fastapi`. On Railway, replace it with the private hostname (e.g. `backend.railway.internal:8000`) or set it via a build arg.

### Step 5 — Deploy

```bash
# Using the CLI
railway login
railway link        # select your project
railway up --service backend
railway up --service frontend
```

Or push to `main` — the `deploy.yml` GitHub Actions workflow handles it automatically when `DEPLOY_TARGET=railway` is set in your repository variables and `RAILWAY_TOKEN` is set in secrets.

### Step 6 — Verify

```bash
curl https://your-backend.up.railway.app/health
```

---

## Deploying to Render

### Step 1 — Create services

In the Render dashboard:

1. **New Web Service** → connect your GitHub repo
2. Set **Root directory** to `backend`, **Dockerfile** to `./backend/Dockerfile`
3. Repeat for the frontend with root directory `frontend`

### Step 2 — Add databases

- **New PostgreSQL** — Render injects `DATABASE_URL`
- **New Redis** — Render injects `REDIS_URL`

### Step 3 — Environment variables

For the backend service, add the same variables as the Railway section above.

### Step 4 — Disk for Ollama (optional self-hosted)

If running Ollama on Render, attach a **Disk** (Render → your service → Disks) at `/root/.ollama` (minimum 10 GB for `codellama`).

### Step 5 — Deploy

Push to `main`. Set `DEPLOY_TARGET=render` in your repository variables and add `RENDER_API_KEY`, `RENDER_BACKEND_SERVICE_ID`, and `RENDER_FRONTEND_SERVICE_ID` as repository secrets. The `deploy.yml` workflow triggers Render deploy hooks automatically.

---

## Self-hosted VPS (Docker Compose)

### Step 1 — Copy files to server

```bash
rsync -av --exclude node_modules --exclude .git \
  ./ user@your-server:/opt/ai-review/
```

### Step 2 — Create production env file

```bash
ssh user@your-server
cd /opt/ai-review
cat > .env.prod <<'EOF'
POSTGRES_PASSWORD=<strong-password>
DATABASE_URL=postgresql://reviewer:<strong-password>@postgres:5432/reviews
REDIS_URL=redis://redis:6379
SECRET_KEY=<python -c "import secrets; print(secrets.token_hex(32))">
OLLAMA_URL=http://ollama:11434
ALLOWED_ORIGINS=https://your-domain.com
WORKERS=2
EOF
```

### Step 3 — Deploy

```bash
IMAGE_TAG=latest docker compose -f docker-compose.prod.yml --env-file .env.prod up -d
```

### Step 4 — Pull the model on the server

```bash
docker compose -f docker-compose.prod.yml exec ollama ollama pull codellama
```

---

## Monitoring & logs

### View live logs

```bash
# All services
docker compose logs -f

# Single service
docker compose logs -f fastapi

# Production
docker compose -f docker-compose.prod.yml logs -f fastapi
```

### Structured log fields

Every request log line contains:

```
2024-01-15T14:32:01 | INFO     | app.main | → POST /api/v1/reviews/submit  request_id=abc123  client=1.2.3.4
2024-01-15T14:32:04 | INFO     | app.main | ← POST /api/v1/reviews/submit  request_id=abc123  status=202  elapsed_ms=2847
```

Use `request_id` (returned as the `X-Request-ID` response header) to correlate frontend errors with backend logs.

### Health endpoint

```bash
# Poll continuously
watch -n 5 'curl -s http://localhost:8000/health | python -m json.tool'
```

The response includes individual status for `database`, `redis`, and `ollama`. An overall `"status": "degraded"` means at least one backing service is unreachable but the API itself is running.

### Prometheus metrics

The `/metrics` endpoint exposes Prometheus-compatible counters and histograms:

```bash
curl http://localhost:8000/metrics
```

Key metrics:

| Metric | Type | Labels | Description |
|---|---|---|---|
| `review_requests_total` | Counter | `language`, `cached` | Total reviews submitted |
| `review_duration_milliseconds` | Histogram | `language` | Review processing time |
| `review_cache_hits_total` | Counter | — | Reviews served from cache |
| `review_cache_misses_total` | Counter | — | Reviews requiring a full LLM pass |

To scrape with Prometheus, add this to your `prometheus.yml`:

```yaml
scrape_configs:
  - job_name: ai-reviewer
    static_configs:
      - targets: ['fastapi:8000']
```

### Analytics API

Aggregated platform statistics are available at `GET /api/v1/analytics` (requires auth):

```bash
curl -H "Authorization: Bearer $TOKEN" \
  "http://localhost:8000/api/v1/analytics?days=30"
```

Download as CSV:

```bash
curl -H "Authorization: Bearer $TOKEN" \
  "http://localhost:8000/api/v1/analytics/export?days=30" \
  -o analytics.csv
```

### Database inspection

```bash
# Count reviews
docker compose exec postgres psql -U reviewer -d reviews \
  -c "SELECT language, count(*) FROM review GROUP BY language ORDER BY count DESC;"

# Cache hit rate
docker compose exec postgres psql -U reviewer -d reviews \
  -c "SELECT cached, count(*) FROM review GROUP BY cached;"
```

---

## Troubleshooting

### `fastapi` exits immediately on startup

The app refuses to start if the database is unreachable. Check postgres health:

```bash
docker compose ps postgres
docker compose logs postgres
```

If postgres is healthy but the backend still fails:

```bash
docker compose logs fastapi | grep -E "ERROR|RuntimeError"
```

### Ollama returns empty reviews

The `ollama` container needs the model pulled before it can serve requests. If reviews come back with only a single `info`-severity issue saying "temporarily unavailable", the static-analysis fallback ran because Ollama wasn't ready:

```bash
docker compose exec ollama ollama list          # check if model is present
docker compose exec ollama ollama pull codellama
```

### `codellama` is too slow on my machine

Codellama 7B requires ~8 GB RAM and benefits from a GPU. Options:

1. Use a smaller model: `docker compose exec ollama ollama pull codegemma:2b`
2. Then set `OLLAMA_MODEL=codegemma:2b` in `backend/.env.dev` and restart `fastapi`
3. Enable GPU passthrough — uncomment the `deploy.resources` block in `docker-compose.yml`

### Frontend shows "Network error" after submit

The Vite dev server proxies `/api` requests to `http://fastapi:8000` inside Docker. If you are running the frontend **outside** Docker, the target must be `http://localhost:8000`. The proxy target is controlled by the `VITE_API_TARGET` environment variable:

```bash
# Running frontend locally (outside Docker)
VITE_API_TARGET=http://localhost:8000 npm run dev
```

### Port conflicts

If 5173, 8000, 5432, or 6379 are already in use:

```bash
# Find the process using a port
lsof -i :8000       # macOS / Linux
netstat -ano | findstr :8000   # Windows

# Or remap in docker-compose.yml
ports:
  - "8001:8000"   # host:container
```

### Running tests in Docker

```bash
docker compose run --rm fastapi pytest -v
```
