# AI Code Review Agent

A production-grade AI-powered code review tool. Paste any code snippet and get back structured feedback on security vulnerabilities, performance issues, style violations, and bugs — with line-level suggestions and confidence scores. Runs entirely on a local [Ollama](https://ollama.ai) LLM: **zero external API costs, zero data sent off-device.**

---

## Features

- **AI-powered review** — sends code to a locally-hosted `codellama` (or any Ollama model) and parses the structured JSON response into typed issues
- **16 languages** — Python, JavaScript, TypeScript, Java, Go, Rust, C, C++, C#, Ruby, PHP, Swift, Kotlin, Scala, Bash/Shell, SQL
- **Static-analysis fallback** — if Ollama is unreachable, a rule-based pass still catches hardcoded credentials, `eval()`, `SELECT *`, and more
- **Content-addressed cache** — `SHA-256(language + code)` deduplicates identical submissions; repeated calls return in milliseconds with `"cached": true`
- **GitHub PR integration** — webhook endpoint auto-reviews changed files and posts a formatted comment directly to the pull request
- **Analytics dashboard** — platform-wide metrics (reviews per day, cache hit rate, issues by severity) with Recharts graphs and CSV export
- **Prometheus metrics** — `/metrics` scrape endpoint exposes counters and histograms for Grafana
- **Per-user rate limiting** — 10 reviews/minute, 100/day per user via slowapi + Redis
- **Review history** — every submission is persisted per-user; paginate with `limit`/`offset`
- **JWT + API key auth** — Bearer token or `apk_`-prefixed API key on all `/api/v1` routes
- **Dark mode** — system/light/dark toggle, flash-free via `localStorage`
- **Syntax-highlighted editor** — Prism.js with Tomorrow Night theme
- **Export** — download any review as JSON or Markdown

---

## Tech stack

| Layer | Technology |
|---|---|
| Frontend | React 18, TypeScript, Vite, Tailwind CSS, Recharts |
| Editor | react-simple-code-editor + Prism.js |
| HTTP client | Axios with request/response interceptors |
| Backend | FastAPI, Python 3.11, Uvicorn |
| ORM | SQLAlchemy 2.0 (sync sessions, `asyncio.to_thread`) |
| Migrations | Alembic |
| Database | PostgreSQL (prod) / SQLite (dev/test) |
| Cache / rate limiting | Redis (review dedup + slowapi counters) |
| LLM | Ollama (`codellama` default, model is configurable) |
| Metrics | prometheus-client (`/metrics` scrape endpoint) |
| Testing | pytest, pytest-asyncio, httpx TestClient, pytest-cov |
| Type checking | mypy (strict, 28 source files) |
| Linting | flake8 + flake8-bugbear, black |
| CI/CD | GitHub Actions → GHCR → Railway / Render |
| Containers | Docker (multi-stage builds), Docker Compose |

---

## Quick start

### Prerequisites

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) ≥ 24
- [Docker Compose](https://docs.docker.com/compose/) V2 (`docker compose`, not `docker-compose`)

### 1. Clone and start services

```bash
git clone https://github.com/your-org/ai-review.git
cd ai-review
docker compose up
```

This starts five containers: `fastapi` (8000), `frontend` (5173), `postgres`, `redis`, `ollama`.

### 2. Pull the LLM model (first run only)

```bash
docker compose exec ollama ollama pull codellama
```

The model is ~4 GB. It is stored in the `ollama_models` Docker volume and persists across restarts.

### 3. Open the app

```
http://localhost:5173
```

The API docs (Swagger UI) are at `http://localhost:8000/docs`.

### 4. Verify the backend is healthy

```bash
curl http://localhost:8000/health
```

```json
{
  "status": "ok",
  "version": "1.0.0",
  "environment": "development",
  "database": "ok",
  "redis": "ok",
  "ollama": "ok"
}
```

---

## Running without Docker

<details>
<summary>Backend (Python)</summary>

```bash
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env          # edit DATABASE_URL / REDIS_URL / OLLAMA_URL
uvicorn app.main:app --reload
```

</details>

<details>
<summary>Frontend (Node)</summary>

```bash
cd frontend
npm install
npm run dev
```

</details>

---

## Running the tests

```bash
cd backend
pip install -r requirements-dev.txt
pytest -v
```

Coverage report (enforces ≥ 80% — currently 91%):

```bash
pytest --cov=app --cov-report=html
open htmlcov/index.html
```

---

## Linting and type checking

```bash
cd backend

# Format (auto-fix)
black app/

# Lint
flake8 app/

# Type check (0 errors across 28 source files)
mypy app/
```

---

## Database migrations

Alembic manages the schema. In development, `create_all()` runs on startup for convenience. In production, run migrations explicitly before deploying a new version:

```bash
cd backend

# Apply all pending migrations
alembic upgrade head

# Check current revision
alembic current

# Create a new migration after model changes
alembic revision --autogenerate -m "add index on reviews.language"
```

---

## Project structure

```
ai-review/
├── backend/
│   ├── alembic/
│   │   ├── env.py                  # Alembic migration environment
│   │   ├── script.py.mako          # Migration file template
│   │   └── versions/
│   │       └── 20240115_0001_initial_schema.py
│   ├── app/
│   │   ├── main.py                 # FastAPI app, middleware, exception handlers
│   │   ├── config.py               # pydantic-settings, @lru_cache singleton
│   │   ├── database.py             # SQLAlchemy engine, SessionLocal, get_db
│   │   ├── models.py               # Review, ReviewCache, User ORM models
│   │   ├── schemas.py              # Pydantic request/response schemas
│   │   ├── auth.py                 # JWT / API key auth dependency
│   │   ├── metrics.py              # Prometheus counters and histograms
│   │   ├── rate_limit.py           # slowapi Limiter factory
│   │   ├── routers/
│   │   │   ├── auth.py             # POST /auth/register, /login, /refresh, /me
│   │   │   ├── code_review.py      # POST /submit, GET /history, /:id, DELETE /:id
│   │   │   ├── analytics.py        # GET /analytics, /analytics/export
│   │   │   ├── health.py           # GET /api/v1/health (detailed)
│   │   │   └── webhooks.py         # POST /webhooks/github
│   │   └── services/
│   │       ├── github_service.py   # GitHub API client, HMAC verification, PR files
│   │       ├── ollama_service.py   # LLM integration, JSON parsing, retry logic
│   │       └── review_service.py   # Orchestration, caching, static analysis
│   ├── alembic.ini
│   ├── mypy.ini
│   ├── pytest.ini                  # addopts: --cov --cov-fail-under=80
│   ├── .flake8
│   ├── .env.example
│   ├── Dockerfile                  # Multi-stage, non-root, tini PID-1
│   ├── requirements.txt
│   └── requirements-dev.txt
├── frontend/
│   ├── src/
│   │   ├── components/             # CodeReviewForm, ReviewResults, ReviewHistory
│   │   ├── pages/
│   │   │   ├── Dashboard.tsx
│   │   │   ├── AnalyticsPage.tsx   # Recharts graphs + CSV export
│   │   │   ├── HistoryPage.tsx
│   │   │   ├── ReviewPage.tsx
│   │   │   └── SettingsPage.tsx
│   │   ├── hooks/                  # useReviewCode (state, cache, retry)
│   │   ├── services/               # api.ts — axios client with typed methods
│   │   └── types/                  # TypeScript interfaces mirroring FastAPI schemas
│   ├── Dockerfile                  # nginx production build
│   ├── Dockerfile.dev              # Vite dev server
│   └── nginx.conf
├── docker-compose.yml              # Local development stack
├── docker-compose.prod.yml         # Production stack
├── README.md
├── DEPLOYMENT.md
├── API_DOCS.md
├── ARCHITECTURE.md
└── .github/workflows/
    ├── test.yml                    # lint + typecheck + pytest on every PR
    └── deploy.yml                  # build images → push GHCR → Railway/Render
```

---

## API summary

| Method | Path | Auth | Description |
|---|---|---|---|
| `POST` | `/api/v1/reviews/submit` | ✓ | Submit code for AI review (rate-limited) |
| `GET` | `/api/v1/reviews/history` | ✓ | Paginated review history |
| `GET` | `/api/v1/reviews/{id}` | ✓ | Fetch a single review |
| `DELETE` | `/api/v1/reviews/{id}` | ✓ | Delete an owned review |
| `GET` | `/api/v1/analytics` | ✓ | Platform analytics (rolling window) |
| `GET` | `/api/v1/analytics/export` | ✓ | Download analytics as CSV |
| `POST` | `/auth/register` | — | Create a user account |
| `POST` | `/auth/login` | — | Exchange credentials for JWT |
| `POST` | `/webhooks/github` | HMAC | Receive GitHub PR events |
| `GET` | `/health` | — | Aggregated service health |
| `GET` | `/metrics` | — | Prometheus scrape endpoint |
| `GET` | `/docs` | — | Interactive Swagger UI |

See [API_DOCS.md](API_DOCS.md) for full request/response schemas and error codes.

---

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for setup instructions, code-style rules, testing requirements, and the pull-request process.

---

## Deployment

See [DEPLOYMENT.md](DEPLOYMENT.md) for step-by-step guides for Railway, Render, and self-hosted VPS deployment.

---

## License

MIT — see [LICENSE](LICENSE).
