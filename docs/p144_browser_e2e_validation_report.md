# SarvaAI P1.4.4 — Final Acceptance & Browser Validation Report

**Date:** 2026-12-28
**Environment:** Windows (PowerShell 5.1), Vite dev server (`http://localhost:5173`, PID `23564`), FastAPI backend (`http://127.0.0.1:8000`, PID `24568`, `--reload`), isolated headless Google Chrome (`Chrome/159.0.8154.113`) launched with a temporary `--user-data-dir` on CDP port `9222` and connected via Playwright `1.66.1` `connect_over_cdp("http://127.0.0.1:9222")`.
**Overall P1.4.4 Status:** **PARTIAL PASS — All Browser 429, Signed-Out Redirect, Pesticide Safety, and Markdown Checks Verified (Two-Account Live Isolation & CIB&RC/PPQS Label API Remain Blocked; Not Production-Ready)**

> **Security & Privacy Note:** No credentials, passwords, emails, JWTs, API keys, cookies, Authorization headers, or `.env` values appear in this report. Authenticated screenshots remain only in private conversation scratch storage (sidebar displays account email) and are not copied into `docs/`.

---

## 1. Isolated Browser `429` & Regression Validation Results (Current Run)

| Check | Status | HTTP / Redirect | Exact Rendered Output / Evidence | Uncaught JS Errors | Console Error Count |
| --- | --- | --- | --- | --- | --- |
| **Environment check** (`5173`, `8000`, `9222`) | **PASS** | `5173` & `8000` listening; `9222` initially closed | Launched dedicated headless Chrome with temp `--user-data-dir` on `9222`; user's personal Chrome profile untouched. | N/A | N/A |
| **Signed-out `/agriculture` → `/login`** | **PASS** | `http://localhost:5173/login` (`redirected_to_login: true`) | Email input, password input, and `"Sign in to SarvaAI"` heading rendered (`01_signed_out_redirect.png`). `ProtectedRoute.tsx` unchanged. | `0` | `1` (`404 Not Found` resource) |
| **Authenticated `/agriculture` load** | **PASS** | Real Supabase sign-in via `/login` | `#agri-question` rendered cleanly; `0` real LLM/search quota used (`POST /api/v1/agriculture/ask` intercepted for all checks below). | `0` | `0` |
| **CASE A — FastAPI standard `429` envelope** (`{"error":{"code":"http_error","message":"Rate limit reached. Please wait before trying again."}}`, `Retry-After: 42`) | **PASS** | `429` (intercepted) | `"Rate limit reached: Rate limit reached. Please wait before trying again. Please wait about 42 second(s) before trying again."` — `has_double_period: false`, `has_retry_after_42s: true`, `ends_cleanly_before_wait: true` (`02_case_a_429.png`). *(Minor cosmetic note: phrasing repeats when backend message itself says `"Rate limit reached."` / `"Please wait..."`.)* | `0` | `1` (intentional `429` response) |
| **CASE B — Non-envelope fallback `429`** (`{"detail":"Request failed with status 429"}`, `Retry-After: 15`) | **PASS** | `429` (intercepted) | `"Rate limit reached: Request failed with status 429. Please wait about 15 second(s) before trying again."` — `has_double_period: false`, `has_retry_after_15s: true`, `has_clean_period_after_429: true` (`03_case_b_429.png`). | `0` | `1` (intentional `429` response) |
| **Normal `200` fixture UI render** (intercepted safe JSON) | **PASS** | `200` (intercepted) | `rendered_article: true`, `has_double_asterisk: false`, `has_source_card: true`. | `0` | `0` |
| **Cleanup** | **PASS** | Port `9222` verified closed | `chrome_terminated: true`, `temp_profile_removed: true`, `port 9222 : CLOSED (CLEAN)`. No project files or existing screenshots deleted. | N/A | N/A |

---

## 2. Full P1.4.4 Acceptance Matrix

| Check | Method | Status | Exact Result |
| --- | --- | --- | --- |
| Backend pytest (all suites + P1.4.4 tests) | Automated | **PASS** | `179 passed, 1 warning in 21.33s` (`0` failed; pre-existing warning in `test_auth_and_isolation.py`). |
| Frontend typecheck & production build | Automated | **PASS** | `tsc --noEmit` exit `0`; `vite build` transformed `2285` modules in `19.91s` (chunk >500 kB warning). |
| Secret scan (11 P1.4.4 source/test/doc files) | Static | **PASS** | Exit `0`, `0` matches. |
| `429` punctuation normalization (Node unit check) | Automated | **PASS** | `5/5` cases passed. |
| Live Upstash Redis REST E2E (`validate_upstash_redis_e2e.py`) | Live Backend | **PASS** | `concurrent_allowed: 3`, `concurrent_blocked: 5`, `extra_blocked: true`, `retry_after_positive: true`, `allowed_after_expiry: true`, `prod_fail_closed_status: 503`. |
| Live Supabase Auth E2E (`validate_supabase_auth_e2e.py`) | Live Backend | **PASS** | Missing `401`, invalid `401`, authenticated Agriculture `200`. |
| Live Browser E2E — EN / TE / Both / Pesticide Safety `v3` / Claim Formatting `v2` | Live CDP (prior run) | **PASS** | EN had `0` Telugu chars; TE had `0` English heading; Both rendered cleanly; `pymetrogen_06g_present: false`; `prohibited_rates_in_article/claims/sources: []`; `has_double_asterisk_in_article/claims: false`; static non-overlapping header (`header_bottom_after_scroll_500: -436`). |
| Isolated Browser CDP — Signed-out `/login` redirect, Case A `429`, Case B `429`, `200` fixture | Isolated CDP (this run) | **PASS** | Verified above with `0` uncaught JS errors and full cleanup. |
| **Two-account live cross-user isolation** | Live E2E | **BLOCKED** | Only **one** test account is configured; no second account was created, invented, or mocked. Single-account check returned `404` on random UUID; `POST /api/v1/agriculture/ask` is stateless. |
| **Authoritative live CIB&RC / PPQS pesticide label API** | External Integration | **NOT AVAILABLE** | Numerical pesticide dosages remain unconditionally blocked. |
| **Live unmocked browser `429` exhaustion against Redis** | Live Browser | **NOT TESTED** | Avoids consuming live LLM/search quota; Redis `429` itself passed live in `validate_upstash_redis_e2e.py`. |

---

## 3. Files Modified & Rules Compliance

- **Modified in this final browser validation run:** [p144_browser_e2e_validation_report.md](file:///c:/Users/user/OneDrive/Desktop/bhuvi/serva_ai/docs/p144_browser_e2e_validation_report.md) only.
- **Not modified in this run:** backend business logic, auth logic, `ProtectedRoute.tsx`, pesticide safety logic, frontend source files (`Agriculture.tsx` punctuation fix from previous step retained), `.env` files, `package.json`, `pyproject.toml`, or review ZIP files.
- **No real LLM/search quota consumed**, no user accounts created, no commits or pushes made, and **no P1.4.5 work started**.
- **Minor non-blocking polish notes:**
  - Case A `429` banner slightly repeats `"Rate limit reached."` / `"Please wait..."` when the backend message already includes those phrases (punctuation itself is clean).
  - Signed-out `/login` page logged 1 `404 (Not Found)` console message.
