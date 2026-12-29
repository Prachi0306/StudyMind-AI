# StudyMind AI

**StudyMind AI** is an AI-powered study assistant built for college students to upload text-based study PDFs, ask grounded questions across one or multiple documents with verifiable page citations, and generate Easy / Medium / Hard MCQ quizzes with source explanations.

> **Current Status:** **Milestone 3 (M3 — PDF Upload & Processing)** complete.  
> Streamed PDF upload validation, isolated `pypdf` subprocess extraction, page-bounded chunking, durable PostgreSQL job queue with lease recovery, Qdrant ID-set verification, private object storage adapters, and document rename/retry/delete UI are active. Grounded RAG chat & citations (M5–M6) and quiz generation (M8) remain scheduled for later milestones.

---

## Technology Stack

- **Frontend:** React 19, TypeScript, Vite, React Router, TanStack Query, Tailwind CSS
- **Backend:** Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, Uvicorn
- **Database:** PostgreSQL (Neon / PostgreSQL 16+)
- **Future External Providers (M3+ behind clean interfaces):** Cloudflare R2 (object storage), Qdrant Cloud (vector store), hosted Embeddings & LLM providers (pending official terms/privacy gate approval)
- **Testing & CI:** pytest, Ruff, mypy, Vitest, React Testing Library, GitHub Actions

---

## Architecture Overview

StudyMind AI follows a **modular monolith** design (`ARCHITECTURE.md` v3.1):

- **PostgreSQL is the single source of truth** for users, documents, extracted page chunks, durable jobs, conversations, citations, quizzes, and attempts.
- **Database-level ownership integrity:** Join tables (`conversation_documents`, `quiz_documents`, `quiz_attempts`, `quiz_attempt_answers`) enforce same-owner and same-quiz invariants via composite unique constraints and composite foreign keys—not application checks alone.
- **Same-origin `/api` proxy:** In development (Vite proxy) and production (`vercel.json` rewrite), the SPA calls `/api/*` on its own origin so refresh cookies remain `HttpOnly`, `SameSite=Strict`, and narrowed to `/api/v1/auth`.
- **Replaceable provider boundaries:** `backend/app/providers/` defines `StorageProvider`, `VectorStoreProvider`, `EmbeddingProvider`, and `LLMProvider` protocols so external services never leak into domain logic.

---

## Project Structure

```text
StudyMind AI/
├── PRD.md                           # Authoritative Product Requirements Document
├── ARCHITECTURE.md                  # Authoritative Technical Architecture v3.1
├── .env.example                     # Root environment variable reference
├── .gitignore
├── vercel.json                      # Vercel build + /api/* rewrite + security headers
├── render.yaml                      # Render FastAPI web service definition
├── .github/workflows/ci.yml         # Frontend + Backend + PostgreSQL migration CI
├── backend/
│   ├── alembic/
│   │   ├── env.py
│   │   ├── script.py.mako
│   │   └── versions/
│   │       └── 0001_initial_schema.py   # 17-table schema with composite ownership FKs
│   ├── app/
│   │   ├── api/v1/                  # Versioned HTTP routers (health, system)
│   │   ├── core/                    # Settings, structured JSON logging, exceptions, security
│   │   ├── db/                      # SQLAlchemy Base, naming conventions, session/pooling
│   │   ├── models/                  # ORM models for M1-M8 schema
│   │   ├── providers/               # Storage, VectorStore, Embedding, LLM protocols
│   │   ├── repositories/            # User-scoped data access base
│   │   ├── schemas/                 # Pydantic request/response contracts
│   │   ├── services/                # Business logic & M2-M8 service boundaries
│   │   ├── workers/                 # Durable job runner contract (M3+)
│   │   └── main.py                  # FastAPI factory & middleware
│   ├── tests/                       # pytest suite (health, config, errors, migrations)
│   ├── alembic.ini
│   ├── pyproject.toml
│   ├── requirements.txt
│   └── requirements-dev.txt
└── frontend/
    ├── src/
    │   ├── components/
    │   │   ├── layout/              # AppShell, Sidebar, TopHeader, MobileNav
    │   │   └── ui/                  # Reusable design system primitives
    │   ├── lib/api/                 # Typed API client, cold-start detector, TanStack hooks
    │   ├── pages/                   # Dashboard, Documents, Chat, Quiz Center, History, Settings
    │   ├── test/                    # Vitest + React Testing Library suites
    │   ├── App.tsx
    │   └── main.tsx
    ├── eslint.config.js
    ├── package.json
    ├── tailwind.config.ts
    ├── tsconfig.json
    ├── vite.config.ts
    └── vitest.config.ts
```

---

## Prerequisites

- **Python:** 3.12+
- **Node.js:** 20+ (tested with Node 24) and npm 10+
- **PostgreSQL:** 15+ (local PostgreSQL or Neon connection string)

---

## Local Setup

### 1. Configure Environment Variables

Copy `.env.example` into `backend/.env` and update `DATABASE_URL`:

```powershell
Copy-Item .env.example backend\.env
```

Key variables:
- `DATABASE_URL`: PostgreSQL connection string (`postgresql+psycopg://postgres:postgres@localhost:5432/studymind`)
- `CORS_ORIGINS`: JSON list or comma-separated allowed origins (default `["http://localhost:5173"]`, also used for exact `Origin` validation on cookie-bearing `/refresh` and `/logout` requests)
- `JWT_SECRET_KEY`: Must be overridden outside `development` / `test` (minimum 32 bytes)
- `JWT_ISSUER` / `JWT_AUDIENCE`: Expected `iss` / `aud` claims for access JWTs
- `COOKIE_SECURE`: Defaults to `false` in `development`/`test` (so local `http://localhost:5173` works over Vite proxy) and `true` in `staging`/`production` (cannot be `false` in staging/production)
- `AUTH_RATE_LIMIT_MAX_ATTEMPTS` / `AUTH_RATE_LIMIT_WINDOW_SECONDS`: Fixed-window PostgreSQL rate limit per IP+route on `/signup`, `/login`, and `/refresh`
- `AI_ENABLED`: Keep `false` until provider privacy/terms gates are closed

### 2. Backend Setup & Database Migrations

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt

# Apply initial schema to PostgreSQL
alembic upgrade head

# Start FastAPI server
uvicorn app.main:app --reload --port 8000
```

Health & authentication endpoints:
- `GET http://127.0.0.1:8000/health/live` — Process liveness (no DB query)
- `GET http://127.0.0.1:8000/health/ready` — Safe DB readiness check (`200` or `503`)
- `GET http://127.0.0.1:8000/api/v1/system/status` — Safe metadata, limits, and active capability flags
- `POST /api/v1/auth/signup` — Register with normalized email + Argon2id password (`201`)
- `POST /api/v1/auth/login` — Authenticate and issue access JWT + rotating refresh cookie (`200`)
- `POST /api/v1/auth/refresh` — Rotate refresh cookie with reuse detection & family revocation (requires matching `Origin` + `X-CSRF-Token`)
- `POST /api/v1/auth/logout` — Revoke refresh token family and clear cookies (requires matching `Origin` + `X-CSRF-Token`)
- `GET /api/v1/auth/me` — Return authenticated user derived strictly from Bearer JWT
- `POST /api/v1/documents` — Upload PDF (`<= 10 MB`), validate signature, store privately, enqueue ingestion (`201`)
- `GET /api/v1/documents` — List owned active documents with status/search filters
- `GET /api/v1/documents/{id}` & `/status` — Metadata and processing progress (`404` if missing or foreign)
- `PATCH /api/v1/documents/{id}` — Rename owned document
- `POST /api/v1/documents/{id}/retry` — Retry failed ingestion
- `GET /api/v1/documents/{id}/file` — Ownership-checked PDF stream
- `DELETE /api/v1/documents/{id}` — Tombstone, purge chunks, redact derived snippets, and queue durable storage/vector cleanup

### 3. Frontend Setup

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api/*` to `http://127.0.0.1:8000`.

---

## Running Tests & Quality Checks

### Backend

```powershell
cd backend
ruff check app tests alembic
mypy app tests
pytest
```

To run backend tests directly against PostgreSQL:

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5432/studymind_test"
pytest
```

### Frontend

```powershell
cd frontend
npm run typecheck
npm run lint
npm test
npm run build
```

---

## Deployment (Vercel + Render + Neon)

1. **PostgreSQL (Neon):** Create a project and separate dev/staging/prod database branches. Apply migrations deliberately (`alembic upgrade head`) against staging before production.
2. **Backend (Render):** Deploy `render.yaml` (`rootDir: backend`). Configure `DATABASE_URL`, `CORS_ORIGINS`, and `ENVIRONMENT=production` (Render auto-generates `JWT_SECRET_KEY`). Health check path is `/health/live`.
3. **Frontend (Vercel):** Update the `/api/:path*` rewrite destination in `vercel.json` to your deployed Render URL before deploying.

### Day-4 Go/No-Go Verification Checklist

Before closing infrastructure spikes on live Vercel + Render hosts, measure and record:
- [ ] 10 MB upload path through Vercel `/api` rewrite
- [ ] 30-second API request through Vercel `/api` rewrite
- [ ] Refresh-cookie (`HttpOnly; SameSite=Strict; Path=/api/v1/auth`) round-trip through proxy
- [ ] Forwarded client IP extraction using trusted proxy headers
- [ ] 100-page / 10 MB PDF parse peak memory (< 400 MB target) with concurrent `/health/live` responsiveness

---

## Milestone Roadmap

| Milestone | Status | Scope |
|---|---|---|
| **M1 — Foundation** | **Complete** | App shell, UI system, FastAPI, 17-table schema, Alembic, health endpoints, CI, docs |
| **M2 — Authentication** | **Complete** | Signup/login/logout, Argon2id, JWT + rotating refresh cookies, reuse detection, CSRF, protected UI |
| **M3 — PDF Upload & Processing** | **Complete** | Streamed PDF upload, isolated `pypdf` subprocess, page-bounded chunking, durable leased jobs, Qdrant verification, rename/delete UI |
| M4–M6 — Retrieval & Chat | Upcoming | Multi-PDF filtered RAG, refusal thresholds, page citations, PDF.js viewer |
| M7 — Management | Upcoming | Document rename/delete cleanup, conversation history delete |
| M8–M10 — Quizzes & Release | Upcoming | Difficulty-tiered MCQs, deterministic scoring, security hardening, RAG evaluation |
