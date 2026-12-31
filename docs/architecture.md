# SarvaAI Architecture Overview

## Core Design Principles

1. **Zero fake AI or mock data in production:** Every AI response, weather lookup, web search, and analytics calculation uses a real provider or real computation. When an external credential is missing or unavailable, the API explicitly reports the unavailable state (`503` / `configured: false`).
2. **Backend secret isolation:** AI keys, search keys, weather keys, database credentials, and JWT/Supabase service-role secrets remain exclusively in the FastAPI backend.
3. **Bilingual by design (English + Telugu):** The AI orchestrator (Phase 4) produces structured answers with Simple English, Simple Telugu, and Additional Information sections while respecting user language preferences (`both`, `en`, `te`).
4. **User-level isolation:** Every relational table carrying user content includes `user_id` ownership and authorization checks at the endpoint and retrieval layers (including pgvector filtering for RAG).
5. **Untrusted input boundaries:** Uploaded files, images, web pages, and executable code are treated as untrusted inputs. Code execution runs in an isolated sandbox service with CPU/memory/time/network restrictions.

## High-Level Data Flow

```text
React + TypeScript + Tailwind SPA (Vercel)
        │  HTTPS / REST (/api/v1/*)
        ▼
FastAPI Backend (Docker / ASGI)
  ├── Middleware: Request ID, Security Headers, CORS, Rate Limiting
  ├── Auth & Authorization Layer
  ├── Centralized AI Orchestrator (intent, language, routing, validation)
  ├── Domain Services (Study, MBA, Agriculture, Weather, Research, Astrology, Analytics, Vision, Voice)
  ├── RAG Pipeline (validation -> extract/OCR -> chunk -> multilingual embed -> pgvector -> cite)
  └── Code Sandbox Client (isolated container service)
        │
        ├── PostgreSQL 16 + pgvector
        ├── AI Model Provider (Gemini / OpenAI / Anthropic adapter)
        ├── Weather API Provider (Open-Meteo default, no key required; OpenWeatherMap optional)
        └── Web Search API Provider
```

## Phase Breakdown

- **Phase 1 (Current):** Project skeleton, typed config, structured logging, secret redaction, security headers, health/readiness endpoints, Vite/React/TS/Tailwind foundation, pytest & TypeScript verification.
- **Phases 2–15:** Implemented incrementally with tests and verification after each phase.
