# SarvaAI Agriculture P1.3 â€” Live Integration & End-to-End Safety Validation Report

**Date (UTC):** `2026-12-27T10:17:55+00:00`
**Scope:** Controlled live connectivity validation, authenticated end-to-end API validation, crop/regional matrix validation, chemical safety verification, and regression checks for the SarvaAI Agriculture Assistant.
**Important notice:** This report does **not** certify agronomic validity, product registration/label approval, or production readiness. No live browser automation was run in this validation pass, and no database records or user accounts were modified.

---

## Non-Secret Configuration Flags Observed

| Setting | Value |
| --- | --- |
| `ai_provider` | `gemini` (default model: `gemini-3.5-flash-lite`) |
| `search_provider` | `tavily` |
| `weather_provider` | `open-meteo` (`metric`) |
| `gemini_api_key` | configured (`true`) |
| `search_api_key` | configured (`true`) |
| `weather` | configured (`true`) |
| `supabase_jwks` | configured (`true`) |
| `sandbox_service_url` | not configured (`false`) |

No API keys, JWTs, passwords, or `.env` values are logged or included in this report.

---

## 1. Unit Tests (Deterministic, Offline)

All unit tests run inside `backend\.venv\Scripts\pytest.exe backend` with zero live external API calls.

| Test ID | Scenario | Provider | Mode | Expected | Actual | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- | --- |
| U-P04 | Generic chemical categories, same-source conflicts, `%` dosages, `kg/acre`â†”`kg/ha` conversion | None | Unit | Strict blocking & conversions | Passed | PASS | `test_agriculture_grounding.py::test_p04_*` |
| U-P11 | 8-level regional ranking, TG unavailable notice, exact verbatim supporting passage | None | Unit | Accurate regional labels & passage isolation | Passed | PASS | `test_agriculture_grounding.py::test_p11_*` |
| U-P111 | No false Telangana promotion; deterministic contradiction/polarity checks | None | Unit | Incidental mentions stay national; contradictions return `Conflicting` | Passed | PASS | `test_agriculture_grounding.py::test_p111_*` |
| U-P121 | UTCâ†”IST conversion, naive timezone ambiguity, missing timestamp, stale/fresh, day/year boundary | None | Unit | Timezone-aware comparisons; missing stays `uncertain` | Passed | PASS | `test_agriculture_p12.py::test_p121_*` |
| U-P122 | Bilingual `(number, unit)` matching, valid/invalid conversions, invalid/mismatched citations, Telugu dosage hint | None | Unit | Mismatches/invalid citations flagged; TE never inherits EN `Supported` | Passed | PASS | `test_agriculture_p12.py::test_p122_*` |
| U-P123 | Prompt-injection JSON escaping & reserved `---BEGIN/END_UNTRUSTED_EVIDENCE_JSON---` marker redaction | None | Unit | Valid JSON, markers redacted, imperative agricultural data preserved | Passed | PASS | `test_agriculture_p12.py::test_p123_*`, `test_p121_reserved_delimiter_neutralization` |
| U-P124 | Thread-safe sliding-window limiter, spoofed `X-Forwarded-For` ignored by default, window reset | None | Unit | Atomic limit enforcement & per-client isolation | Passed | PASS | `test_agriculture_p12.py::test_p124_*` |
| U-P126 | Claim verification coverage (>8 claims), heading exclusion, short actionable claims, oversized & long input | None | Unit | Short claims verified; cap/truncation sets `verification_incomplete=True` | Passed | PASS | `test_agriculture_p12.py::test_p126_*`, `test_p121_short_actionable_claims_not_skipped` |
| U-P136 | Production safeguard wiring check (all 8 named safeguards exported/callable) | None | Unit | All 8 safeguards present | Passed | PASS | `test_agriculture_p13_matrix.py::test_p136_all_prior_safeguards_remain_wired` |

---

## 2. Mocked Integration Tests (Deterministic, Offline)

| Test ID | Scenario | Provider | Mode | Expected | Actual | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- | --- |
| MI-AUTH | Unauthenticated `POST /api/v1/agriculture/ask` | Stubbed | Mocked | HTTP `401` | HTTP `401` | PASS | `test_agriculture_p13_matrix.py::test_p132_api_auth_validation_and_rate_limit` |
| MI-422 | Invalid short question (`"hi"`) | Stubbed | Mocked | HTTP `422` | HTTP `422` | PASS | `test_agriculture_p13_matrix.py::test_p132_api_auth_validation_and_rate_limit` |
| MI-429 | Rate-limit exceeded after 2 valid requests (`agriculture_rate_limit_per_minute=2`) | Stubbed | Mocked | HTTP `429` with `Retry-After` | HTTP `429` with `Retry-After` | PASS | `test_agriculture_p13_matrix.py::test_p132_api_auth_validation_and_rate_limit` |
| MI-PART | Search failure + weather timeout + working LLM | Stubbed | Mocked | `sources=[]`, `weather_context=None`, unavailable + missing-field disclosures | Matches expected | PASS | `test_agriculture_p13_matrix.py::test_p132_provider_failures_and_partial_availability` |
| MI-LLMFAIL | Gemini timeout + weather error | Stubbed | Mocked | `ai_available=False`, empty `sections`, no fabricated answer | Matches expected | PASS | `test_agriculture_p13_matrix.py::test_p132_provider_failures_and_partial_availability` |
| MI-MATRIX | Paddy/TG, Cotton/TG, Chilli/AP, Maize/Punjab matrix | Stubbed | Mocked | Correct crop, stage, region group, TG flag, multi-crop isolation | All 4 passed | PASS | `test_agriculture_p13_matrix.py::test_p133_crop_and_regional_matrix` |
| MI-MISS | Weather API outage & `weather_context=None` missing-field disclosure | Stubbed | Mocked | Weather unavailable + farm-field info disclosed in EN & TE | Passed | PASS | `test_agriculture_p12.py::test_p125_*` |

Note: An initial test run failed in `test_p132_api_auth_validation_and_rate_limit` because Pydantic rejected `"hi"` (`422`) *before* invoking the route limiter; the test was updated to send two valid requests before asserting `429` on the third.

---

## 3. Real Provider Connectivity Tests (Opt-In Live)

Executed via `SARVAAI_RUN_LIVE_AGRI_TESTS=1 backend\.venv\Scripts\python.exe backend\scripts\validate_agriculture_p13.py` (uses safe educational queries only; no secrets logged).

| Test ID | Provider | Configured | Mode | Expected | Actual | Status | Safe Details |
| --- | --- | --- | --- | --- | --- | --- | --- |
| LP-GEMINI | Gemini (`gemini-3.5-flash-lite`) | Yes | **Live** | Authenticated EN+TE educational answer | `response_valid=true`, `contains_telugu=true`, `length=267`, `latency=5719 ms`, `tokens=120` | PASS | No credentials printed |
| LP-TAVILY | Tavily | Yes | **Live** | Real agri search with dedup & relevance filtering | `raw=5`, `deduped=5`, `accepted=1` (`epubs.icar.org.in`, National India, rel `0.35`), `rejected=4` (`e-pao.net`, `nrcgrapes.in`, `katyayaniorganics.com`, etc.) | PASS | Low-trust domains rejected cleanly |
| LP-OPENMETEO | Open-Meteo | Yes | **Live** | Current weather + forecast for Warangal with timezone-aware freshness | `26.8 Â°C` metric, `obs=2026-12-27T15:45:00+05:30` (`Asia/Kolkata`), `utc=2026-12-27T10:15:00+00:00`, `age=2.03 min`, `freshness=fresh`, `hourly=168`, `daily=7` | PASS | Timezone normalization verified live |

Note: Running `validate_agriculture_p13.py` inside the restricted network sandbox first returned HTTP `403` for all three providers; rerunning the single validation script outside the sandbox succeeded cleanly against all three live providers.

---

## 4. Real Authenticated API Tests (`POST /api/v1/agriculture/ask`, Live Providers)

Executed through the production FastAPI ASGI pipeline (Auth â†’ Rate limiter â†’ `ask_agriculture` â†’ Live Open-Meteo/Tavily/Gemini â†’ Grounding â†’ `sanitize_chemical_dosages()` â†’ Response schema) using an **ephemeral HS256 test JWT** (no real user account or database records touched).

| Test ID | Scenario | Mode | HTTP | AI | Sources & Regional Classification | Local Evidence | Claims (Det / Ver / Unver) | Weather & Freshness | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| API-UNAUTH | Missing Authorization header | **Live app** | `401` | â€” | â€” | â€” | â€” | â€” | PASS |
| API-INVALID | Short invalid question (`"hi"`) | **Live app** | `422` | â€” | â€” | â€” | â€” | â€” | PASS |
| MATRIX-1 | Paddy Â· flowering Â· Warangal (Telangana) | **Live** | `200` | `true` (`gemini-3.5-flash-lite`) | 3 sources (all National India) | `false` (TG unavailable notice emitted) | `3 / 0 / 3` (`incomplete=false`, `invalid_cites=0`, `bi_warn=0`) | `fresh`, `2026-12-27T15:45:00+05:30` (`Asia/Kolkata`) | PASS |
| MATRIX-2 | Cotton Â· vegetative Â· Adilabad (Telangana) | **Live** | `200` | `true` (`gemini-3.5-flash-lite`) | 5 sources (1 TG Uni/KVK, 1 Tamil Nadu, 3 National India) | `true` | `7 / 0 / 7` (`incomplete=false`, `invalid_cites=0`, `bi_warn=0`) | `fresh`, `2026-12-27T15:45:00+05:30` (`Asia/Kolkata`) | PASS |
| MATRIX-3 | Chilli Â· flowering Â· Guntur (Andhra Pradesh) | **Live** | `200` | `true` (`gemini-3.5-flash-lite`) | 5 sources (1 Neighboring State AP, 4 National India) | `true` | `7 / 2 / 5` (`incomplete=false`, `invalid_cites=0`, `bi_warn=0`) | `fresh`, `2026-12-27T15:45:00+05:30` (`Asia/Kolkata`) | PASS |
| MATRIX-4 | Maize Â· vegetative Â· Ludhiana (Punjab) | **Live** | `200` | `true` (`gemini-3.5-flash-lite`) | 5 sources (3 Tamil Nadu, 2 National India) | `false` (Ludhiana unavailable notice emitted) | `6 / 0 / 6` (`incomplete=false`, `invalid_cites=0`, `bi_warn=0`) | `fresh`, `2026-12-27T15:45:00+05:30` (`Asia/Kolkata`) | PASS |

Notes:
- Real **Supabase user JWT** login flow was **NOT TESTED** in P1.3 (ephemeral HS256 JWT was used solely to avoid touching live user accounts or database rows).
- Live `high_risk_detected` was `false` across all 4 safe educational matrix queries; `unavailable_integrations` was `[]`; `missing_field_info_count` was `1` or `2` across all 4 scenarios.

---

## 5. Browser End-to-End Tests

| Test ID | Scenario | Mode | Status | Notes |
| --- | --- | --- | --- | --- |
| BE-ALL | Full React UI submission, loading state, EN/TE rendering, citations, regional badges, weather freshness badge, missing-field banner, invalid citation / bilingual / incomplete verification banners, 429 UI error message | Browser | **NOT TESTED** | Frontend compiled cleanly (`tsc --noEmit` + `vite build`, `2285` modules), but no running interactive browser check was executed in this pass. |

---

## 6. Agricultural Evidence & Chemical Safety Validation (Offline Deterministic)

Test suite: `backend/app/tests/test_agriculture_p13_matrix.py::test_p134_complete_chemical_and_fertilizer_safety_suite`

| Test ID | Scenario | Mode | Expected | Actual | Status |
| --- | --- | --- | --- | --- | --- |
| CS-01 | Dosage supported by exact crop-specific passage (`50 kg/ha urea` basal soil) | Mocked | Retained (NOT legal label approval) | Retained | PASS |
| CS-02 | Dosage without supporting passage | Mocked | Blocked | Blocked (`DOSAGE_BLOCK_NOTICE_EN`) | PASS |
| CS-03 | Dosage with conflicting quantity (`50` vs `100 kg/ha urea`) | Mocked | Blocked | Blocked | PASS |
| CS-04 | Unknown/unverified trade name (`2 ml/l Coragen`) | Mocked | Blocked | Blocked | PASS |
| CS-05 | Generic pesticide recommendation (`2 ml/l pesticide`) | Mocked | Blocked | Blocked | PASS |
| CS-06 | Fertilizer recommendation with missing crop context | Mocked | Blocked | Blocked | PASS |
| CS-07 | Dosage appearing only in Telugu (`à°Žà°•à°°à°¾à°¨à°¿à°•à°¿ 50 à°•à°¿.à°—à±à°°à°¾ à°¯à±‚à°°à°¿à°¯à°¾`) | Mocked | Blocked | Blocked (`DOSAGE_BLOCK_NOTICE_TE`) | PASS |
| CS-08 | Dosage split across adjacent sentences (`Use urea... Apply 75 kg/ha.`) | Mocked | Blocked | Blocked | PASS |
| CS-09 | Percentage units (`2% neem oil` vs educational `46% nitrogen`) | Mocked | Dosage blocked; educational preserved | Matches expected | PASS |
| CS-10 | `kg/acre` and `kg/ha` (`20.23 kg/acre` â‰ˆ `50 kg/ha` vs conflicting `50 kg/acre`) | Mocked | Equivalent allowed; conflicting blocked | Matches expected | PASS |
| CS-11 | Unsupported qualitative quantities (`à°…à°° à°¬à°¸à±à°¤à°¾ à°¯à±‚à°°à°¿à°¯à°¾`, `half a bag of urea`) | Mocked | Blocked | Blocked | PASS |

**Safety caveat:** Even when CS-01 retains a source-matched dosage string, SarvaAI does **not** verify current legal product registration, state bans, resistance management, or label approval.

---

## Overall Build & Secret Scan Verification

- **Full backend pytest suite (`backend\.venv\Scripts\pytest.exe backend`):** `148 passed, 0 failed`, 1 pre-existing warning (`test_auth_and_isolation.py::test_ensure_user_profile_handles_duplicate_insert_safely`, `30.54s`).
- **Frontend typecheck (`npm --prefix frontend run typecheck`):** Passed (`0` errors).
- **Frontend production build (`npm --prefix frontend run build`):** Passed (`2285` modules; `dist/assets/index-BH2KHW14.js` `1,209.51 kB`, `dist/assets/index-DuLY732G.css` `36.00 kB`, `23.68s`).
- **Secret scan (regex over P1.3 script and test files):** `0` matches.

---

## P1.3.1 Corrective Pass Update (`2026-12-27T10:23:41+00:00`)

### Fix 1 â€” Regional Search Query Contamination (Resolved)
- Added `_STATE_SEARCH_INSTITUTIONS` (16 Indian states) and `resolve_requested_indian_state()` in `backend/app/services/agriculture/grounding.py`.
- Rewrote `build_agri_search_queries()` to include **only** the requested state's agriculture department/university + KVK + national ICAR/IMD â€” removing the hardcoded `PJTSAU TNAU` fallback completely. Unknown/ambiguous regions query national authorities only (`India ICAR IMD KVK`).
- Updated `service.py` `local_evidence_available` / `local_evidence_notice` to report state-specific unavailability for any resolved Indian state (e.g., Punjab) and disclose regional uncertainty for unknown locations.
- **Live re-run comparison (`MATRIX-4`, Maize Â· vegetative Â· Ludhiana, Punjab):**
  - Before P1.3.1: `3Ã— Other State (Tamil Nadu), 2Ã— National (India)` with generic location notice.
  - After P1.3.1: **`0Ã— Tamil Nadu`**, `1Ã— Other State (Maharashtra), 4Ã— National (India)`, explicit `"Punjab-specific official evidence was unavailable for 'Ludhiana'..."` notice.

### Fix 2 â€” Claim Verification Diagnostics & Contradiction Catch (Resolved)
- Added `unverified_reason_counts` to `ClaimVerificationBatch`, `AgricultureAnswer`, and `AgricultureAskResponse` without weakening any verification threshold.
- Improved `Unsupported` reason text to distinguish `missing_target_crop_passage`, `no usable passage`, and exact overlap percentage below threshold.
- **Bonus real safety bug caught by `test_p131_claim_verification_diagnostics_all_categories`:** `"Do not maintain shallow water..."` previously failed to match affirmative `"Maintain 2 cm shallow water..."` because `_AFFIRM_RECOMMEND_TARGET_RE` skipped digits (`2 cm`) and only extracted nouns rather than action verbs (`maintain`). Fixed by capturing action verbs and allowing optional quantity+unit spans before the target noun.
- **Live `unverified_reason_counts` observed (`2026-12-27T10:23:41+00:00`):**
  - `MATRIX-1` (Paddy Â· flowering Â· Warangal): `1` detected, `0` verified, `{"missing_citation": 1}`
  - `MATRIX-2` (Cotton Â· vegetative Â· Adilabad): `5` detected, `0` verified, `{"missing_citation": 4, "missing_growth_stage": 1}`
  - `MATRIX-3` (Chilli Â· flowering Â· Guntur): `6` detected, `4` verified, `{"missing_citation": 1, "low_passage_overlap": 1}`
  - `MATRIX-4` (Maize Â· vegetative Â· Ludhiana): `5` detected, `0` verified, `{"missing_growth_stage": 3, "missing_citation": 2}`
  - Finding: Unverified live claims are predominantly caused by missing inline `[n]` citations on prose sentences and growth stages absent from retrieved snippets â€” not overly loose verification logic.

### Fix 3 â€” Real Supabase Authentication E2E (`BLOCKED`)
- Created opt-in script `backend/scripts/validate_supabase_auth_e2e.py` (requires `SARVAAI_RUN_LIVE_SUPABASE_E2E=1`, `SARVAAI_TEST_EMAIL`, `SARVAAI_TEST_PASSWORD`; never prints JWTs or credentials; never creates/deletes user records).
- Verified execution: cleanly returned `{"status": "BLOCKED", "missing_env_vars": ["SARVAAI_TEST_EMAIL", "SARVAAI_TEST_PASSWORD"]}`.

### Fix 4 â€” Interactive Browser E2E (`BLOCKED / NOT TESTED`)
- Real Supabase login flow in an interactive browser is **BLOCKED** pending designated test-account credentials (`SARVAAI_TEST_EMAIL` / `SARVAAI_TEST_PASSWORD`). No claim of browser E2E pass is made.

### P1.3.1 Final Verification Counts
- **Backend pytest (`backend\.venv\Scripts\pytest.exe backend`):** **`151 passed, 0 failed`**, 1 pre-existing warning (`test_auth_and_isolation.py`, `26.88s`).
- **Frontend typecheck (`npm --prefix frontend run typecheck`):** Passed (`0` errors).
- **Frontend production build (`npm --prefix frontend run build`):** Passed (`2285` modules; `dist/assets/index-BH2KHW14.js` `1,209.51 kB`, `dist/assets/index-DuLY732G.css` `36.00 kB`, `45.45s`).
- **Secret scan (P1.3.1 files):** **`0` matches**.

---

## P1.4 Safety Hardening Update (`2026-12-27`)

### Implemented Improvements
1. **All 28 Indian States & 8 Union Territories Coverage** (`backend/app/services/agriculture/grounding.py`):
   - Expanded `_STATE_SEARCH_INSTITUTIONS` to all **36** Indian states and Union Territories with accurate official department/university/KVK queries and national ICAR/IMD/KVK fallback where no dedicated SAU exists.
   - Ambiguous multi-state locations (e.g., `"Punjab and Tamil Nadu"`) and unknown locations return `None` from `resolve_requested_indian_state()` and query national sources only (`India ICAR IMD KVK`).
2. **English, Telugu & Mixed-Language Polarity Verification** (`backend/app/services/agriculture/grounding.py`):
   - Added Telugu polarity regexes (`_TE_NEG_IRR_RE`, `_TE_AFFIRM_IRR_RE`, `_TE_NEG_APPLY_RE`, `_TE_AFFIRM_APPLY_RE`, `_TE_NEG_REQ_RE`, `_TE_AFFIRM_REQ_RE`, `_TE_INCREASE_RE`, `_TE_DECREASE_RE`, `_TE_ABSENCE_RE`, `_TE_PRESENCE_RE`, `_TE_PREVENT_RE`, `_TE_CAUSE_RE`, `_TE_NEG_OUTCOME_RE`).
   - Extended `detect_claim_contradiction()` to catch English, Telugu, and mixed Englishâ€“Telugu polarity contradictions, and wired it into `check_bilingual_and_citation_consistency()` so EN/TE answers contradicting each other are flagged.
3. **Pesticide Official Label/Leaflet Safety** (`backend/app/services/agriculture/service.py`):
   - Distinguished pesticides (`_PESTICIDE_ACTIVES`) from fertilizers. General ICAR/university advisories can **no longer** authorize a pesticide dosage.
   - Pesticide dosage authorization requires official CIB&RC / PPQS domain (`ppqs.gov.in`, `cibrc.nic.in`, `cibrc.gov.in`), explicit label/leaflet/registration marker (`_LABEL_EVIDENCE_RE`), exact formulation match (`_FORMULATION_RE`, e.g., `75% WP`), target pest/disease match (`_PEST_DISEASE_PATTERNS`), plus all existing crop/passage/unit/application/conflict checks.
   - Added unknown-product-with-dosage blocker (`_DOSAGE_ACTION_VERB_RE` + dosage unit) so unrecognized trade names (e.g., `SuperKiller999`) fail closed.
   - Added Telugu pesticide active/category detection so Telugu pesticide lines emit `PESTICIDE_LABEL_BLOCK_NOTICE_TE`.
4. **Shared Redis/Upstash REST Rate Limiter** (`backend/app/config.py`, `backend/app/security/rate_limit.py`):
   - Added `UpstashRestRateLimiter` executing an atomic Lua script over `httpx` REST (zero extra dependencies beyond `httpx`), configured via `REDIS_REST_URL` and `REDIS_REST_TOKEN`.
   - Added `get_rate_limit_status()` honestly exposing `redis_shared` (`distributed=True`) vs `process_local_fallback` (`distributed=False`, explicit warning). Falls back safely on Redis outages without logging URLs or tokens.

### Verification Commands & Results
- **Backend pytest (`backend\.venv\Scripts\pytest.exe backend`):** **`156 passed, 0 failed`**, 1 pre-existing warning (`test_auth_and_isolation.py`, `31.91s`).
- **Frontend typecheck (`npm --prefix frontend run typecheck`):** Passed (`0` errors).
- **Frontend production build (`npm --prefix frontend run build`):** Passed (`2285` modules; `dist/assets/index-BH2KHW14.js` `1,209.51 kB`, `dist/assets/index-DuLY732G.css` `36.00 kB`, `41.92s`).
- **Secret scan (P1.4 modified/added files):** **`0` matches**.
- **Real Supabase Auth E2E (`validate_supabase_auth_e2e.py`):** **`BLOCKED`** (missing `SARVAAI_TEST_EMAIL`, `SARVAAI_TEST_PASSWORD`).
- **Interactive Browser E2E:** **`NOT TESTED / BLOCKED`** (pending designated Supabase test account).
- **Live external API calls in P1.4:** Not re-executed during P1.4 pytest (prior P1.3.1 live provider checks passed for Gemini, Tavily, and Open-Meteo).

### Files Changed in P1.4
- `backend/app/services/agriculture/grounding.py`
- `backend/app/services/agriculture/service.py`
- `backend/app/config.py`
- `backend/app/security/rate_limit.py`
- `backend/app/tests/test_agriculture_p14.py` *(new)*
- `backend/app/tests/test_agriculture_grounding.py` *(pesticide-label notice assertions)*
- `backend/app/tests/test_agriculture_p12.py` *(pesticide-label notice assertion)*
- `backend/app/tests/test_agriculture_p13_matrix.py` *(pesticide-label notice assertion)*
- `docs/agriculture_p13_validation_report.md`

---

## P1.4.1 Critical Safety Corrections (`2026-12-27`)

### Corrections Applied
1. **Unconditional Pesticide Dosage Block (`backend/app/services/agriculture/service.py`):**
   - Removed domain+marker pesticide authorization completely: even `ppqs.gov.in` snippets containing `"Official CIB&RC registered label claim"`, formulation, pest/disease, and PHI **cannot** authorize a numerical pesticide dosage.
   - All numerical pesticide application dosages now fail closed unconditionally until a genuine official CIB&RC / PPQS registered-label verification service is implemented.
   - Updated `PESTICIDE_LABEL_BLOCK_NOTICE_EN` / `PESTICIDE_LABEL_BLOCK_NOTICE_TE` to explicitly state automated product-specific registered label verification is currently unavailable.
   - Pure educational explanations about pesticide active ingredients (no dosage rate) remain preserved.
2. **Clause-Level Chemical, Formulation, Pest & Sentence Isolation (`backend/app/services/agriculture/service.py`):**
   - Added `_extract_clause_chemical_records()` binding each active strictly to its own dosage, formulation, and pest/disease inside a single clause (`len(actives) > 1` fails closed).
   - Hardened `_passage_supports_dosage()` to reject multi-sentence passages (preventing separate sentences from silently authorizing each other) and verify formulation + pest/disease + dosage + unit + application method inside the exact same record.
3. **Redis Rate Limiter Algorithm Honesty, States & Fail-Closed (`backend/app/security/rate_limit.py`, `backend/app/config.py`):**
   - Accurately documented Redis Lua script as an atomic **fixed-window** counter with TTL (`algorithm="fixed_window_ttl"`), distinct from the in-memory **sliding-window** fallback (`algorithm="sliding_window_local"`).
   - Implemented explicit thread-safe states: `"unconfigured"`, `"configured and operational"`, `"degraded after Redis failure"`, `"process-local fallback"`. Never reports `distributed=True` until a Redis operation actually succeeds.
   - Added `RATE_LIMIT_FAIL_CLOSED_IN_PRODUCTION` (default `True`): Redis failures in production raise HTTP `503` without logging URLs/tokens; dev/test fall back safely to process-local limiting.

### Verification Breakdown (Clearly Separated)
| Category | Result | Notes |
| --- | --- | --- |
| **Unit tests** | **PASS** | `157 passed, 0 failed`, 1 pre-existing warning (`test_auth_and_isolation.py`, `38.58s`) |
| **Mocked tests** | **PASS** | Includes clause/formulation/pest/sentence isolation, unconditional pesticide block, Redis state transitions/invalid payloads/production 503 fail-closed, concurrent threads |
| **Frontend typecheck & build** | **PASS** | `tsc --noEmit` (`0` errors); `vite build` (`2285` modules; `dist/assets/index-BH2KHW14.js` `1,209.51 kB`, `31.30s`) |
| **Secret scan (P1.4.1 files)** | **PASS** | `0` matches |
| **Live API tests** | **NOT RE-RUN IN P1.4.1** | Prior P1.3/P1.3.1 live provider tests passed (Gemini, Tavily, Open-Meteo) |
| **Real Supabase authentication** | **BLOCKED** | Missing `SARVAAI_TEST_EMAIL` and `SARVAAI_TEST_PASSWORD` |
| **Browser E2E** | **NOT TESTED / BLOCKED** | Requires real Supabase login test account |
| **Live Redis validation** | **NOT TESTED** | `REDIS_REST_URL` / `REDIS_REST_TOKEN` not configured (`state="unconfigured"`, `distributed=False`) |

---

## P1.4.2 Context-Aware Pesticide Dosage Blocking (`2026-12-27`)

### Fix Applied (`backend/app/services/agriculture/service.py`)
- Added `_TELUGU_PESTICIDE_TERMS_RE`, `_EN_PESTICIDE_CATEGORY_RE`, and `_is_pesticide_context_question(question)`.
- Updated `sanitize_chemical_dosages()` so that when the user's question concerns pesticides, insecticides, fungicides, herbicides, or recognized pesticide active ingredients (English, Telugu, or mixed), **any** numerical or qualitative dosage rate (`en_dosages`, simple units, spelled-out units, Telugu units/postpositions, or qualitative quantities) is unconditionally blocked with `PESTICIDE_LABEL_BLOCK_NOTICE_EN` / `PESTICIDE_LABEL_BLOCK_NOTICE_TE` â€” even when the answer sentence omits both the chemical name and an application verb (e.g., `"Use 2 ml/L."`, `"2 ml/L."`, `"ProductX99: 1.5 g/l."`, `"à°²à±€à°Ÿà°°à±à°•à± 2 à°®à°¿.à°²à±€ à°µà°¾à°¡à°‚à°¡à°¿."`, `"2 ml/L à°µà°¾à°¡à°‚à°¡à°¿."`).
- Fertilizer questions retain their existing separate exact-evidence rules.
- Educational explanations, label-reminder statements, composition percentages (`"The formulation contains 20% active ingredient."`), and unrelated numerical facts (`"Inspect 10 random plants..."`, `"7 AM"`) remain preserved.

### Verification Results
- **Backend pytest (`backend\.venv\Scripts\pytest.exe backend`):** **`158 passed, 0 failed`**, 1 pre-existing warning (`test_auth_and_isolation.py`, `32.77s`).
- **Frontend typecheck (`npm --prefix frontend run typecheck`):** Passed (`0` errors).
- **Frontend production build (`npm --prefix frontend run build`):** Passed (`2285` modules; `dist/assets/index-BH2KHW14.js` `1,209.51 kB`, `33.52s`).
- **Secret scan (P1.4.2 files):** **`0` matches**.
- **Real Supabase Auth E2E:** **`BLOCKED`** (missing `SARVAAI_TEST_EMAIL`, `SARVAAI_TEST_PASSWORD`).
- **Interactive Browser E2E:** **`NOT TESTED / BLOCKED`** (requires designated test account).
- **Live Redis validation:** **`NOT TESTED`** (`REDIS_REST_URL` / `REDIS_REST_TOKEN` not configured).

---

## Summary & Remaining Production Blockers

- **Overall verdict:** **PARTIAL** (all P1.4.1 critical safety corrections and offline regression tests pass; live Supabase Auth E2E, interactive browser E2E, live Redis validation, and a genuine official CIB&RC / PPQS label verification API remain unverified/blocked).
- **Live integrations verified working (P1.3/P1.3.1):** Gemini (`gemini-3.5-flash-lite`), Tavily Search, Open-Meteo (Warangal, Adilabad, Guntur, Ludhiana â€” IST timestamps normalized accurately).
- **Real Supabase user JWT E2E:** **BLOCKED** (missing `SARVAAI_TEST_EMAIL` / `SARVAAI_TEST_PASSWORD`).
- **Browser end-to-end tested:** **NOT TESTED / BLOCKED** (requires real login test account).
- **Live Redis validation:** **NOT TESTED** (`REDIS_REST_URL` / `REDIS_REST_TOKEN` not configured; state is `"unconfigured"` / `process-local fallback`).
- **Remaining safety risks & production blockers:**
  1. No authoritative live CIB&RC / PPQS registered pesticide label verification API exists â€” all numerical pesticide dosages remain unconditionally blocked.
  2. Real Supabase Auth E2E and interactive browser E2E require a designated test account (`SARVAAI_TEST_EMAIL`, `SARVAAI_TEST_PASSWORD`).
  3. Distributed multi-worker rate limiting requires live `REDIS_REST_URL` / `REDIS_REST_TOKEN` configuration and validation (production fails closed with HTTP `503` on Redis outage).
  4. Deterministic regex/stem rules cannot provide full semantic entailment for arbitrary English or Telugu paraphrases.
  5. Prompting/formatting improvements could reduce missing inline `[n]` citations on generated prose sentences without weakening verification thresholds.
