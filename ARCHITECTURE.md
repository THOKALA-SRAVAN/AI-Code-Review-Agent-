# AI Code Review Agent - Architecture

## Overview

Production-grade code review system with zero costs.

## Tech Stack

- **Backend**: FastAPI (Python 3.11+)
- **LLM**: Ollama (local inference)
- **Database**: PostgreSQL (free tier) or SQLite (local dev)
- **Cache**: Redis (in-memory or free tier)
- **Frontend**: React + TypeScript (Vite)
- **Deployment**: Railway or Render
- **Testing**: pytest, jest, integration tests
- **Monitoring**: Prometheus, structured logging
- **CI/CD**: GitHub Actions

## Project Structure

ai-code-reviewer/
├── backend/
│ ├── app/
│ │ ├── init.py
│ │ ├── main.py (FastAPI app)
│ │ ├── config.py (environment config)
│ │ ├── models.py (Pydantic models)
│ │ ├── schemas.py (request/response schemas)
│ │ ├── database.py (SQLAlchemy setup)
│ │ ├── routers/
│ │ │ ├── init.py
│ │ │ ├── code_review.py
│ │ │ ├── health.py
│ │ │ └── analytics.py
│ │ ├── services/
│ │ │ ├── init.py
│ │ │ ├── ollama_service.py
│ │ │ ├── review_service.py
│ │ │ ├── cache_service.py
│ │ │ └── security_service.py
│ │ ├── utils/
│ │ │ ├── init.py
│ │ │ ├── logging.py
│ │ │ ├── code_parser.py
│ │ │ └── validators.py
│ │ └── tests/
│ │ ├── init.py
│ │ ├── conftest.py
│ │ ├── test_review_api.py
│ │ ├── test_services.py
│ │ └── test_integration.py
│ ├── alembic/ (database migrations)
│ ├── requirements.txt
│ ├── requirements-dev.txt
│ ├── .env.example
│ ├── pytest.ini
│ └── Dockerfile
├── frontend/
│ ├── src/
│ │ ├── components/
│ │ │ ├── CodeReviewForm.tsx
│ │ │ ├── ReviewResults.tsx
│ │ │ ├── ReviewHistory.tsx
│ │ │ └── Analytics.tsx
│ │ ├── pages/
│ │ │ ├── Home.tsx
│ │ │ ├── Dashboard.tsx
│ │ │ └── Settings.tsx
│ │ ├── hooks/
│ │ │ ├── useReviewCode.ts
│ │ │ ├── useReviewHistory.ts
│ │ │ └── useAnalytics.ts
│ │ ├── services/
│ │ │ └── api.ts
│ │ ├── types/
│ │ │ └── index.ts
│ │ ├── styles/
│ │ │ └── tailwind.css
│ │ ├── App.tsx
│ │ └── main.tsx
│ ├── public/
│ ├── vite.config.ts
│ ├── package.json
│ ├── tsconfig.json
│ ├── tailwind.config.js
│ └── .env.example
├── docker-compose.yml (local dev)
├── docker-compose.prod.yml (production)
├── .github/
│ └── workflows/
│ ├── test.yml
│ ├── deploy.yml
│ └── lint.yml
├── .gitignore
├── .env.example
├── README.md
├── ARCHITECTURE.md (this file)
├── DEPLOYMENT.md
└── CONTRIBUTING.md

Key Features
MVP (Week 1)

Accept code snippets + language
LLM-powered review via Ollama
Structured issue detection
SQLite storage
Basic web UI

Production Ready (Week 2)

Authentication & authorization
Rate limiting
Caching (Redis)
Async processing
Error handling & logging
Database migrations
API documentation (OpenAPI/Swagger)
Unit & integration tests
GitHub integration (webhooks)

Scale Ready (Week 3)

Multi-tenancy support
Usage analytics
Custom rules engine
Fine-tuned model support
Monitoring & alerts
Horizontal scaling

API Design
Endpoints
POST /api/v1/reviews/submit
Submit code for review
jsonRequest:
{
"code": "...",
"language": "python",
"context": { "file": "app.py" }
}

Response:
{
"review_id": "uuid",
"status": "processing|completed|failed",
"issues": [...],
"processing_time_ms": 1234,
"cached": false
}
GET /api/v1/reviews/{review_id}
Get review details
GET /api/v1/reviews/history
Get user's review history
GET /api/v1/analytics
Get usage analytics
Database Schema
reviews table
sqlCREATE TABLE reviews (
id UUID PRIMARY KEY,
user_id UUID,
code TEXT,
language VARCHAR(50),
issues JSONB,
summary TEXT,
processing_time_ms INT,
cached BOOLEAN,
created_at TIMESTAMP,
updated_at TIMESTAMP
);
Error Handling Strategy

Graceful degradation (fallback to rule-based review if Ollama fails)
Comprehensive logging
User-friendly error messages
Retry logic for transient failures

Deployment Strategy

Docker containers
GitHub Actions for CI/CD
Zero-cost deployment (Railway/Render free tier)
Environment-based config
