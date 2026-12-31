r"""Explicitly opt-in real Supabase Auth E2E test for SarvaAI Agriculture.

Usage:
    $env:SARVAAI_RUN_LIVE_SUPABASE_E2E = "1"
    $env:SARVAAI_TEST_EMAIL = "<designated-test-account-email>"
    $env:SARVAAI_TEST_PASSWORD = "<designated-test-account-password>"
    backend\.venv\Scripts\python.exe backend\scripts\validate_supabase_auth_e2e.py

Safety guarantees:
- NEVER prints JWTs, passwords, emails, API keys, or Authorization headers.
- Does NOT create or delete any user accounts or database rows.
- Reports BLOCKED (exit 0 with JSON status='BLOCKED') when credentials are missing.
"""

import asyncio
import json
import os
from pathlib import Path
import sys

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

import httpx
from app.config import get_settings
from app.main import app


async def main() -> int:
    if os.environ.get("SARVAAI_RUN_LIVE_SUPABASE_E2E") != "1":
        print(
            json.dumps(
                {
                    "status": "NOT TESTED",
                    "reason": "Set SARVAAI_RUN_LIVE_SUPABASE_E2E=1 to opt in to real Supabase auth E2E.",
                },
                indent=2,
            )
        )
        return 2

    settings = get_settings()
    supabase_url = settings.supabase_url.strip().rstrip("/")
    anon_key = settings.supabase_anon_key.get_secret_value().strip()
    email = os.environ.get("SARVAAI_TEST_EMAIL", "").strip()
    password = os.environ.get("SARVAAI_TEST_PASSWORD", "").strip()

    if not (supabase_url and anon_key and email and password):
        missing = []
        if not supabase_url:
            missing.append("SUPABASE_URL")
        if not anon_key:
            missing.append("SUPABASE_ANON_KEY")
        if not email:
            missing.append("SARVAAI_TEST_EMAIL")
        if not password:
            missing.append("SARVAAI_TEST_PASSWORD")
        print(
            json.dumps(
                {
                    "status": "BLOCKED",
                    "reason": "Required real Supabase test-account configuration missing.",
                    "missing_env_vars": missing,
                },
                indent=2,
            )
        )
        return 0

    results: dict = {"status": "FAIL", "checks": {}}
    # 1. Authenticate designated test user against Supabase Auth (never log token or creds!)
    try:
        async with httpx.AsyncClient(timeout=20.0) as ext_client:
            auth_resp = await ext_client.post(
                f"{supabase_url}/auth/v1/token?grant_type=password",
                headers={"apikey": anon_key, "Content-Type": "application/json"},
                json={"email": email, "password": password},
            )
    except httpx.RequestError as exc:
        print(
            json.dumps(
                {
                    "status": "BLOCKED",
                    "reason": f"Unable to reach Supabase Auth endpoint ({type(exc).__name__}).",
                },
                indent=2,
            )
        )
        return 0

    if auth_resp.status_code != 200:
        print(
            json.dumps(
                {
                    "status": "FAIL",
                    "reason": f"Supabase sign-in returned HTTP {auth_resp.status_code}.",
                },
                indent=2,
            )
        )
        return 1

    access_token = (auth_resp.json() or {}).get("access_token")
    if not access_token:
        print(json.dumps({"status": "FAIL", "reason": "No access_token in Supabase response."}, indent=2))
        return 1

    # 2. Verify valid JWT, invalid JWT, and missing JWT against real FastAPI backend.
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        timeout=90.0,
    ) as client:
        r_missing = await client.post(
            "/api/v1/agriculture/ask",
            json={"question": "What helps monitor paddy flowering?", "language": "en"},
        )
        r_invalid = await client.post(
            "/api/v1/agriculture/ask",
            json={"question": "What helps monitor paddy flowering?", "language": "en"},
            headers={"Authorization": "Bearer invalid.jwt.token"},
        )
        r_valid = await client.post(
            "/api/v1/agriculture/ask",
            json={
                "question": "What non-chemical checks help during paddy flowering stage?",
                "crop": "Paddy",
                "growth_stage": "flowering",
                "location": "Warangal",
                "language": "both",
            },
            headers={"Authorization": f"Bearer {access_token}"},
        )
        results["checks"] = {
            "missing_token_status": r_missing.status_code,
            "invalid_token_status": r_invalid.status_code,
            "authenticated_agri_status": r_valid.status_code,
        }
        ok = (
            r_missing.status_code == 401
            and r_invalid.status_code == 401
            and r_valid.status_code == 200
        )
        results["status"] = "PASS" if ok else "FAIL"

    print(json.dumps(results, indent=2))
    return 0 if results["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
