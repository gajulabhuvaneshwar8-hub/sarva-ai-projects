# SarvaAI

[![CI](https://github.com/gajulabhuvaneshwar8-hub/sarva-ai-project/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/gajulabhuvaneshwar8-hub/sarva-ai-project/actions/workflows/ci.yml)

> **One AI. Every Question. Every Language. Every Solution.**

SarvaAI is a full-stack, multilingual AI platform providing Simple English and Simple Telugu explanations, document RAG, image understanding, voice transcription and responses, web research with citations, live weather & agriculture guidance, CSV/Excel analytics, traditional astrology readings, study & exam preparation, and isolated sandboxed code execution.

## Project Status

All core domain modules are implemented and tested on `main`, backed by **GitHub Actions CI** (`.github/workflows/ci.yml` — backend pytest on Python 3.12, frontend typecheck, Vitest, and production build) and multi-stage security hardening (Stages A, B1–B5).

## Features & Live Modules

| Module | Route | Capabilities |
| :--- | :--- | :--- |
| **Ask SarvaAI (Chat)** | `/chat` | Bilingual Simple English & Simple Telugu chat with streaming, conversation history, and saved answers. |
| **Documents & RAG** | `/documents` | Upload PDF, DOCX, PPTX, TXT, CSV, or XLSX files for chunked pgvector retrieval with grounded citations. |
| **Study Assistant** | `/study` | BTech (2/5/10-mark, MCQs, revision notes, viva) and MBA (case study, SWOT, marketing, finance, report) formats. |
| **AI Exam Preparation** | `/exam-prep` | Unit-wise question banks, MCQs, mock tests, and revision notes from uploaded study PDFs. |
| **Agriculture AI** | `/agriculture` | Grounded crop advisory with crop-ownership isolation, uncertainty preservation, pesticide dosage blocking, and source redaction. |
| **Weather Assistant** | `/weather` | Authenticated live current weather, hourly, and 7-day forecasts powered by Open-Meteo (no API key required). |
| **Data Analysis** | `/analytics` | CSV/Excel dataset upload, profiling, missing-value/correlation checks, interactive charts, and AI insights. |
| **Web Research** | `/research` | Current web search synthesis with source citations and validated external links. |
| **Vision Assistant** | `/vision` | In-memory bilingual image analysis (`.png`, `.jpg`, `.jpeg`, `.webp`), OCR text extraction, diagram study notes, and custom analysis with strict MIME/extension/magic-byte validation. |
| **Voice Assistant** | `/voice` | In-memory bilingual audio transcription & AI response (`.wav`, `.mp3`, `.webm`, `.ogg`, `.m4a`), browser `MediaRecorder` microphone capture, `<audio>` preview, and optional `speechSynthesis` TTS playback. |
| **Astrology Assistant** | `/astrology` | 12 zodiac/Rashi signs (English, Vedic, Telugu), daily horoscope reflection, birth chart / Kundali overview, two-sign compatibility, and Vedic Q&A with traditional-belief disclaimers. |
| **Coding Assistant** | `/coding` | Static syntax validation and optional Python execution inside the isolated, unprivileged `sandbox_service` container. |
| **Workspace & Account** | `/saved`, `/settings` | Supabase-authenticated workspace isolation, saved answers, preferences, and theme settings. |

## Repository Structure

```text
serva_ai/
├── .github/workflows/
│   └── ci.yml                  # Backend (pytest) + Frontend (typecheck, test, build)
├── backend/                    # FastAPI + SQLAlchemy + Pydantic v2 + PostgreSQL/pgvector
│   ├── app/
│   │   ├── api/                # Versioned REST endpoints (/api/v1/...)
│   │   ├── models/             # SQLAlchemy ORM models
│   │   ├── schemas/            # Pydantic request/response schemas
│   │   ├── security/           # Supabase JWT auth, client IP, async Redis rate limiting, audit
│   │   ├── services/           # Modular domain & AI services
│   │   │   ├── ai/             # Orchestrator, providers, prompts, language parsing
│   │   │   ├── rag/            # Ingestion, chunking, embeddings, retrieval
│   │   │   ├── agriculture/
│   │   │   ├── astrology/
│   │   │   ├── weather/
│   │   │   ├── research/
│   │   │   ├── analytics/
│   │   │   ├── exam_prep/
│   │   │   ├── study/
│   │   │   ├── vision/
│   │   │   ├── voice/
│   │   │   └── code_sandbox/
│   │   ├── tests/              # Pytest automated test suite
│   │   ├── utils/              # Credential-redacted JSON logging, exception handlers
│   │   ├── config.py           # Typed environment & production security validation
│   │   ├── database.py         # Async/sync SQLAlchemy database plumbing + readiness probe
│   │   └── main.py             # FastAPI app factory & security headers middleware
│   ├── .env.example
│   ├── Dockerfile              # Runtime-only production image
│   ├── pyproject.toml
│   ├── requirements.txt        # Runtime dependencies
│   └── requirements-dev.txt    # Dev & test dependencies (-r requirements.txt)
├── frontend/                   # React + TypeScript + Vite + Tailwind CSS
│   ├── src/
│   │   ├── components/
│   │   ├── contexts/
│   │   ├── data/
│   │   ├── hooks/
│   │   ├── pages/
│   │   ├── services/
│   │   ├── styles/
│   │   ├── test/               # Vitest + React Testing Library smoke tests
│   │   ├── types/
│   │   └── utils/
│   ├── .env.example
│   ├── vitest.config.ts
│   └── vercel.json
├── sandbox_service/            # Isolated, non-root HTTP Python execution sandbox
├── docs/                       # Architecture & validation reports
├── docker-compose.yml          # Local PostgreSQL 16 + pgvector (bound to 127.0.0.1)
└── docker-compose.sandbox.yml  # Hardened sandbox container profile
```

## Quick Start (Local Development)

### 1. Database (PostgreSQL + pgvector)

```powershell
docker compose up -d postgres
```

### 2. Backend

```powershell
cd backend
copy .env.example .env
uv venv --python 3.12
uv pip install -r requirements-dev.txt
.venv\Scripts\uvicorn app.main:app --reload --port 8000
```

Health & docs endpoints:
- `GET http://localhost:8000/api/v1/health` (liveness)
- `GET http://localhost:8000/api/v1/health/ready` (readiness)
- `GET http://localhost:8000/docs` (OpenAPI docs; disabled when `ENVIRONMENT=production`)

### 3. Frontend

```powershell
cd frontend
copy .env.example .env
npm install
npm run dev
```

Frontend runs at `http://localhost:5173` and proxies `/api` requests to `http://localhost:8000`.

## Testing & Verification

Run from the repository root:

```powershell
# Backend (263 passed)
backend\.venv\Scripts\pytest.exe backend -q

# Frontend
npm --prefix frontend run typecheck
npm --prefix frontend run test:run   # 7 files / 18 tests passed
npm --prefix frontend run build
```

GitHub Actions (`.github/workflows/ci.yml`) runs these checks automatically on every `push` and `pull_request` to `main` with minimal `contents: read` permissions.

## Security & Production Notes

- **Dependency split & lockfile:** Production builds install only hash-verified runtime packages from [backend/requirements.lock](backend/requirements.lock) (`56` packages, generated from [backend/requirements.txt](backend/requirements.txt) via `uv pip compile --universal --python-version 3.12 --generate-hashes backend/requirements.txt -o backend/requirements.lock`); test tooling (`pytest`, `pytest-asyncio`) lives in [backend/requirements-dev.txt](backend/requirements-dev.txt).
- **Verified Docker builds (Phase 15):** Both `backend/Dockerfile` and `sandbox_service/Dockerfile` pin `python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76`, include `.dockerignore` files, and passed ephemeral smoke tests:
  - `sarvaai-backend:local` (`645MB`, non-root `uid=10001(sarvaai)`, `GET /api/v1/health` HTTP `200`).
  - `sarvaai-sandbox:local` (`178MB`, non-root `uid=10002(sandbox)`, `--read-only` / `--cap-drop ALL` / `no-new-privileges`, `GET /health` HTTP `200`, unauthenticated `POST /execute` HTTP `401`, authenticated exec HTTP `200`, live Linux `SIGXCPU` timeout check `status="timeout"`).
- **Health vs. Readiness:**
  - `/api/v1/health` reports process liveness only.
  - `/api/v1/health/ready` runs a bounded, single-flight database connectivity check and verifies required production Redis rate-limit configuration, returning HTTP `503` when unavailable.
- **Distributed rate limiting:** Configure `REDIS_REST_URL` and `REDIS_REST_TOKEN` (Upstash/Redis REST) in production. The async pooled rate limiter enforces two independent layers (pre-auth IP guard + post-auth user quota) and fails closed in production (`RATE_LIMIT_FAIL_CLOSED_IN_PRODUCTION=true`) rather than falling back to in-memory state.
- **Additional safeguards:** Production startup enforces HTTPS `SUPABASE_URL`, JWT issuer validation, non-default database passwords, and non-wildcard CORS; public `/status` endpoints redact `missing_env_vars` in production; JSON logs redact Bearer/Basic credentials and tracebacks; Vision/Voice uploads are validated in memory with strict extension, MIME, and magic-byte checks; `sandbox_service` fails closed without `SANDBOX_AUTH_TOKEN` and runs non-root with `RLIMIT_CPU` (`SIGXCPU` timeout handling) and memory/network isolation.

## Environment Variables

See [backend/.env.example](backend/.env.example) and [frontend/.env.example](frontend/.env.example).
Never commit `.env` files, API keys, JWTs, or database passwords.

## Phased Development Roadmap

1. Repository inspection & project foundation — Complete
2. Professional UI & responsive dashboard — Complete
3. Authentication & database (PostgreSQL + pgvector) — Complete
4. Real AI chat with English & Telugu — Complete
5. Conversation history & saved answers — Complete
6. Document upload & RAG — Complete
7. BTech & MBA study assistant & exam prep — Complete
8. Web research & citations — Complete
9. Vision / image understanding — Complete
10. Data analysis & visualization — Complete
11. Weather & agriculture assistant — Complete
12. Traditional astrology assistant — Complete
13. Voice assistant — Complete
14. Secure coding assistant & sandbox — Complete
15. CI, security hardening & deployment readiness — Complete (CI, Stages A/B1–B5, hashed lockfile, digest-pinned Dockerfiles & smoke tests verified)
