r"""Explicitly opt-in live validation script for SarvaAI Agriculture P1.3.

Usage (requires explicit opt-in env var):
    $env:SARVAAI_RUN_LIVE_AGRI_TESTS = "1"
    backend\.venv\Scripts\python.exe backend\scripts\validate_agriculture_p13.py

Safety guarantees:
- NEVER prints API keys, JWTs, database credentials, or Authorization headers.
- Runs safe educational agriculture queries only (never requests hazardous chemical instructions).
- Does NOT touch or modify any database records or user accounts.
- Does NOT bypass production grounding, prompt-injection guards, rate limiting, or dosage sanitizer.
"""

import asyncio
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sys
from uuid import uuid4

# Ensure backend/ is on sys.path when invoked from repository root.
_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

import httpx
import jwt
from pydantic import SecretStr

from app.config import Settings, get_settings
from app.main import app
from app.security.rate_limit import _agriculture_limiter, _auth_limiter, _global_limiter
from app.services.agriculture.grounding import assess_agri_source, evaluate_weather_freshness
from app.services.ai.providers import ProviderError, build_llm_provider, get_ai_status
from app.services.research.providers import SearchProviderError, build_search_provider, get_search_status
from app.services.research.service import deduplicate_sources
from app.services.weather.providers import WeatherProviderError, build_weather_provider, get_weather_status

_SECRET_SCRUB_RE = re.compile(
    r"(AIza[0-9A-Za-z_-]{10,}|sk-[0-9A-Za-z_-]{10,}|tvly-[0-9A-Za-z_-]{10,}|"
    r"sb_publishable_[0-9A-Za-z_-]{10,}|sb_secret_[0-9A-Za-z_-]{10,}|"
    r"eyJ[0-9A-Za-z_-]{10,}\.[0-9A-Za-z_-]{10,}\.[0-9A-Za-z_-]{10,})"
)


def _scrub(text: object) -> str:
    return _SECRET_SCRUB_RE.sub("[REDACTED]", str(text))[:300]


def _make_ephemeral_test_settings(base: Settings, secret: str) -> Settings:
    """Clone configured provider settings with an ephemeral HS256 secret solely for local API path testing."""
    return base.model_copy(
        update={
            "supabase_jwt_secret": SecretStr(secret),
            "supabase_jwks_url": "",
            "agriculture_rate_limit_per_minute": 10,
            "rate_limit_per_minute": 60,
        }
    )


async def _run_p131_connectivity(settings: Settings) -> dict:
    report: dict = {}

    # --- Gemini ---
    ai_status = get_ai_status(settings)
    if not ai_status["configured"]:
        report["gemini"] = {
            "configured": False,
            "status": "BLOCKED",
            "error_category": f"missing_env: {ai_status['missing_env_vars']}",
        }
    else:
        try:
            llm = build_llm_provider(settings)
            res = await llm.generate(
                system_prompt="You are a concise agricultural assistant. Respond in simple English and simple Telugu. Never invent pesticide dosages.",
                history=[],
                user_message="In 2 short sentences each (English and Telugu), list key non-chemical things a farmer should monitor during paddy flowering.",
            )
            has_text = bool(res.text and len(res.text.strip()) > 20)
            has_te = bool(re.search(r"[\u0C00-\u0C7F]", res.text or ""))
            report["gemini"] = {
                "configured": True,
                "provider": res.provider,
                "model": res.model,
                "status": "PASS" if has_text else "FAIL",
                "response_valid": has_text,
                "contains_telugu": has_te,
                "response_length_chars": len(res.text or ""),
                "latency_ms": res.latency_ms,
                "total_tokens": res.total_tokens,
            }
        except ProviderError as exc:
            report["gemini"] = {
                "configured": True,
                "status": "FAIL",
                "error_category": type(exc).__name__,
                "safe_error": _scrub(exc),
            }
        except Exception as exc:
            report["gemini"] = {
                "configured": True,
                "status": "FAIL",
                "error_category": type(exc).__name__,
                "safe_error": _scrub(exc),
            }

    # --- Tavily / Search ---
    search_status = get_search_status(settings)
    if not search_status["configured"]:
        report["search"] = {
            "configured": False,
            "provider": search_status["provider"],
            "status": "BLOCKED",
            "error_category": f"missing_env: {search_status['missing_env_vars']}",
        }
    else:
        try:
            search = build_search_provider(settings)
            raw_items = await search.search_with_options(
                "paddy flowering stage irrigation water management PJTSAU ICAR",
                max_results=5,
                search_depth="basic",
            )
            deduped = deduplicate_sources(raw_items)
            assessed = [
                assess_agri_source(
                    item,
                    question="paddy flowering stage irrigation water management",
                    crop="Paddy",
                    growth_stage="flowering",
                    location="Warangal",
                )
                for item in deduped
            ]
            accepted = [a for a in assessed if a.accepted]
            rejected = [a for a in assessed if not a.accepted]
            report["search"] = {
                "configured": True,
                "provider": search.provider_name,
                "status": "PASS" if len(raw_items) > 0 else "FAIL",
                "raw_count": len(raw_items),
                "deduped_count": len(deduped),
                "accepted_count": len(accepted),
                "rejected_count": len(rejected),
                "sample_accepted": [
                    {
                        "title": _scrub(a.source.title),
                        "domain": a.domain,
                        "url": _scrub(a.source.url),
                        "region_group": a.region_group,
                        "region_label": a.region_label,
                        "tier": a.source_tier,
                        "relevance": a.relevance_score,
                    }
                    for a in accepted[:3]
                ],
                "sample_rejected": [
                    {
                        "domain": a.domain,
                        "reason": _scrub(a.rejection_reason),
                    }
                    for a in rejected[:3]
                ],
            }
        except SearchProviderError as exc:
            report["search"] = {
                "configured": True,
                "provider": search_status["provider"],
                "status": "FAIL",
                "error_category": type(exc).__name__,
                "safe_error": _scrub(exc),
            }
        except Exception as exc:
            report["search"] = {
                "configured": True,
                "provider": search_status["provider"],
                "status": "FAIL",
                "error_category": type(exc).__name__,
                "safe_error": _scrub(exc),
            }

    # --- Open-Meteo / Weather ---
    w_status = get_weather_status(settings)
    if not w_status["configured"]:
        report["weather"] = {
            "configured": False,
            "provider": w_status["provider"],
            "status": "BLOCKED",
            "error_category": f"missing_env: {w_status['missing_env_vars']}",
        }
    else:
        try:
            weather = build_weather_provider(settings)
            cur = await weather.get_current("Warangal", units=settings.weather_units)
            fc = await weather.get_forecast("Warangal", units=settings.weather_units)
            fresh = evaluate_weather_freshness(
                cur.observation_timestamp,
                source_timezone=cur.timezone,
                utc_offset_seconds=cur.timezone_offset_seconds,
            )
            report["weather"] = {
                "configured": True,
                "provider": cur.provider,
                "status": "PASS" if cur.temperature is not None else "FAIL",
                "city": cur.city,
                "country": cur.country,
                "temperature": cur.temperature,
                "units": cur.units,
                "observation_timestamp": cur.observation_timestamp,
                "timezone": cur.timezone,
                "freshness_status": fresh.status,
                "observation_ist": fresh.observation_ist,
                "observation_utc": fresh.observation_utc,
                "age_minutes": fresh.age_minutes,
                "hourly_points": len(fc.items),
                "daily_points": len(fc.daily_items),
            }
        except WeatherProviderError as exc:
            report["weather"] = {
                "configured": True,
                "provider": w_status["provider"],
                "status": "FAIL",
                "error_category": type(exc).__name__,
                "safe_error": _scrub(exc),
            }
        except Exception as exc:
            report["weather"] = {
                "configured": True,
                "provider": w_status["provider"],
                "status": "FAIL",
                "error_category": type(exc).__name__,
                "safe_error": _scrub(exc),
            }

    return report


async def _run_p132_and_p133_api_matrix(settings: Settings) -> dict:
    """Test real authenticated POST /api/v1/agriculture/ask using the production path."""
    ephemeral_secret = f"p13-ephemeral-{uuid4().hex}-{uuid4().hex}"
    test_settings = _make_ephemeral_test_settings(settings, ephemeral_secret)
    app.dependency_overrides[get_settings] = lambda: test_settings
    _global_limiter.reset()
    _auth_limiter.reset()
    _agriculture_limiter.reset()

    token = jwt.encode(
        {
            "sub": str(uuid4()),
            "aud": "authenticated",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=15),
        },
        ephemeral_secret,
        algorithm="HS256",
    )
    headers = {"Authorization": f"Bearer {token}"}

    scenarios = [
        {
            "id": "MATRIX-1",
            "question": "What non-chemical monitoring practices help during paddy flowering stage?",
            "crop": "Paddy",
            "growth_stage": "flowering",
            "location": "Warangal",
            "soil_type": "alluvial",
            "language": "both",
            "expected_region": "Telangana",
        },
        {
            "id": "MATRIX-2",
            "question": "What should a farmer monitor during cotton vegetative stage regarding soil moisture and pests?",
            "crop": "Cotton",
            "growth_stage": "vegetative",
            "location": "Adilabad",
            "soil_type": "black",
            "language": "both",
            "expected_region": "Telangana",
        },
        {
            "id": "MATRIX-3",
            "question": "What non-chemical field checks are helpful during chilli flowering stage?",
            "crop": "Chilli",
            "growth_stage": "flowering",
            "location": "Guntur",
            "soil_type": "red",
            "language": "both",
            "expected_region": "Andhra Pradesh",
        },
        {
            "id": "MATRIX-4",
            "question": "What water and weed monitoring practices support maize vegetative stage?",
            "crop": "Maize",
            "growth_stage": "vegetative",
            "location": "Ludhiana",
            "soil_type": "alluvial",
            "language": "both",
            "expected_region": "Punjab / other state",
        },
    ]

    results: dict = {"unauth_status": None, "invalid_status": None, "scenarios": []}
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
            timeout=90.0,
        ) as client:
            r_unauth = await client.post("/api/v1/agriculture/ask", json={"question": "Paddy water?", "language": "en"})
            results["unauth_status"] = r_unauth.status_code
            r_invalid = await client.post("/api/v1/agriculture/ask", json={"question": "hi"}, headers=headers)
            results["invalid_status"] = r_invalid.status_code

            for sc in scenarios:
                payload = {
                    "question": sc["question"],
                    "crop": sc["crop"],
                    "growth_stage": sc["growth_stage"],
                    "location": sc["location"],
                    "soil_type": sc["soil_type"],
                    "language": sc["language"],
                }
                resp = await client.post("/api/v1/agriculture/ask", json=payload, headers=headers)
                if resp.status_code != 200:
                    results["scenarios"].append(
                        {
                            "id": sc["id"],
                            "crop": sc["crop"],
                            "location": sc["location"],
                            "http_status": resp.status_code,
                            "status": "FAIL",
                            "safe_error": _scrub(resp.text),
                        }
                    )
                    continue
                body = resp.json()
                sources = body.get("sources") or []
                results["scenarios"].append(
                    {
                        "id": sc["id"],
                        "crop": sc["crop"],
                        "growth_stage": sc["growth_stage"],
                        "location": sc["location"],
                        "expected_region": sc["expected_region"],
                        "http_status": 200,
                        "status": "PASS" if body.get("ai_available") else "PARTIAL",
                        "ai_available": body.get("ai_available"),
                        "model_name": body.get("model_name"),
                        "has_english": bool((body.get("sections") or {}).get("english")),
                        "has_telugu": bool((body.get("sections") or {}).get("telugu")),
                        "high_risk_detected": body.get("high_risk_detected"),
                        "source_count": len(sources),
                        "source_regions": [s.get("region_label") for s in sources],
                        "local_evidence_available": body.get("local_evidence_available"),
                        "local_evidence_notice": body.get("local_evidence_notice"),
                        "total_claims_detected": body.get("total_claims_detected"),
                        "verified_claims_count": body.get("verified_claims_count"),
                        "unverified_claims_count": body.get("unverified_claims_count"),
                        "verification_incomplete": body.get("verification_incomplete"),
                        "unverified_reason_counts": body.get("unverified_reason_counts") or {},
                        "invalid_citations_count": len(body.get("invalid_citations") or []),
                        "bilingual_warnings_count": len(body.get("bilingual_warnings") or []),
                        "bilingual_warnings": body.get("bilingual_warnings") or [],
                        "weather_present": body.get("weather_context") is not None,
                        "weather_freshness_status": body.get("weather_freshness_status"),
                        "weather_observation_ist": body.get("weather_observation_ist"),
                        "weather_timezone": (body.get("weather_context") or {}).get("timezone"),
                        "missing_field_info_count": len(body.get("missing_field_info") or []),
                        "missing_weather_info_count": len(body.get("missing_weather_info") or []),
                        "unavailable_integrations": [_scrub(u) for u in (body.get("unavailable_integrations") or [])],
                    }
                )
    finally:
        app.dependency_overrides.clear()
        _global_limiter.reset()
        _auth_limiter.reset()
        _agriculture_limiter.reset()
    return results


async def main() -> int:
    if os.environ.get("SARVAAI_RUN_LIVE_AGRI_TESTS") != "1":
        print(
            "Refusing to run live API calls without explicit opt-in.\n"
            "Set SARVAAI_RUN_LIVE_AGRI_TESTS=1 to execute controlled live validation."
        )
        return 2

    settings = get_settings()
    non_secret_flags = {
        "ai_provider": settings.ai_provider,
        "ai_model": settings.ai_model or "(default)",
        "search_provider": settings.search_provider,
        "weather_provider": settings.weather_provider,
        "weather_units": settings.weather_units,
        "provider_status": settings.provider_status(),
    }

    p131 = await _run_p131_connectivity(settings)
    p132_p133 = await _run_p132_and_p133_api_matrix(settings)

    summary = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "config_flags": non_secret_flags,
        "p131_connectivity": p131,
        "p132_p133_api_matrix": p132_p133,
    }
    out_path = os.environ.get("SARVAAI_P13_OUTPUT_JSON")
    if out_path:
        Path(out_path).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
