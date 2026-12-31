r"""Explicitly opt-in live two-account cross-user isolation E2E script for SarvaAI.

Usage (NEVER paste credentials into chat or commit them):
    $env:SARVAAI_RUN_LIVE_TWO_ACCOUNT_E2E = "1"
    $env:SARVAAI_TEST_A_EMAIL = "<account-a-email>"
    $env:SARVAAI_TEST_A_PASSWORD = "<account-a-password>"
    $env:SARVAAI_TEST_B_EMAIL = "<account-b-email>"
    $env:SARVAAI_TEST_B_PASSWORD = "<account-b-password>"
    backend\.venv\Scripts\python.exe backend\scripts\validate_two_account_isolation_e2e.py

Safety guarantees:
- NEVER prints emails, passwords, JWTs, API keys, user IDs, or Authorization headers.
- NEVER creates or deletes Supabase user accounts.
- Creates uniquely tagged temporary records under Account A only, verifies Account B
  cannot read, list, or delete them, verifies spoofed user_id is rejected (422), and
  deletes ONLY the exact records created and positively identified by this run.
- Reports BLOCKED (exit 0, JSON status='BLOCKED') when Account A or B credentials are missing.
"""

import asyncio
import json
import os
from pathlib import Path
import sys
from uuid import uuid4

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

import httpx
from app.config import get_settings
from app.main import app


async def _sign_in(
    client: httpx.AsyncClient,
    supabase_url: str,
    anon_key: str,
    email: str,
    password: str,
) -> tuple[str | None, str | None, int]:
    resp = await client.post(
        f"{supabase_url}/auth/v1/token?grant_type=password",
        headers={"apikey": anon_key, "Content-Type": "application/json"},
        json={"email": email, "password": password},
    )
    if resp.status_code != 200:
        return None, None, resp.status_code
    data = resp.json() or {}
    token = data.get("access_token")
    user_obj = data.get("user") if isinstance(data.get("user"), dict) else {}
    uid = user_obj.get("id")
    return (
        token if isinstance(token, str) and token else None,
        uid if isinstance(uid, str) and uid else None,
        resp.status_code,
    )


async def main() -> int:
    if os.environ.get("SARVAAI_RUN_LIVE_TWO_ACCOUNT_E2E") != "1":
        print(
            json.dumps(
                {
                    "status": "NOT TESTED",
                    "reason": "Set SARVAAI_RUN_LIVE_TWO_ACCOUNT_E2E=1 to opt in to live two-account isolation validation.",
                },
                indent=2,
            )
        )
        return 2

    settings = get_settings()
    supabase_url = settings.supabase_url.strip().rstrip("/")
    anon_key = settings.supabase_anon_key.get_secret_value().strip()
    email_a = os.environ.get("SARVAAI_TEST_A_EMAIL", "").strip()
    password_a = os.environ.get("SARVAAI_TEST_A_PASSWORD", "").strip()
    email_b = os.environ.get("SARVAAI_TEST_B_EMAIL", "").strip()
    password_b = os.environ.get("SARVAAI_TEST_B_PASSWORD", "").strip()

    missing: list[str] = []
    if not supabase_url:
        missing.append("SUPABASE_URL")
    if not anon_key:
        missing.append("SUPABASE_ANON_KEY")
    if not email_a:
        missing.append("SARVAAI_TEST_A_EMAIL")
    if not password_a:
        missing.append("SARVAAI_TEST_A_PASSWORD")
    if not email_b:
        missing.append("SARVAAI_TEST_B_EMAIL")
    if not password_b:
        missing.append("SARVAAI_TEST_B_PASSWORD")

    if missing:
        print(
            json.dumps(
                {
                    "status": "BLOCKED",
                    "reason": "Required live two-account test configuration missing.",
                    "missing_env_vars": missing,
                },
                indent=2,
            )
        )
        return 0

    try:
        async with httpx.AsyncClient(timeout=20.0) as ext:
            token_a, uid_a, st_a = await _sign_in(ext, supabase_url, anon_key, email_a, password_a)
            token_b, uid_b, st_b = await _sign_in(ext, supabase_url, anon_key, email_b, password_b)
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

    if not token_a or not token_b or not uid_a or not uid_b:
        print(
            json.dumps(
                {
                    "status": "FAIL",
                    "reason": "One or both test accounts failed to authenticate.",
                    "account_a_status": st_a,
                    "account_b_status": st_b,
                },
                indent=2,
            )
        )
        return 1

    if uid_a == uid_b:
        print(
            json.dumps(
                {
                    "status": "FAIL",
                    "reason": "Account A and Account B resolved to the same user identity; supply two distinct accounts.",
                },
                indent=2,
            )
        )
        return 1

    hdrs_a = {"Authorization": f"Bearer {token_a}"}
    hdrs_b = {"Authorization": f"Bearer {token_b}"}
    nonce = uuid4().hex[:12]
    marker_title = f"[sarvaai-p145-isolation-{nonce}]"
    created_conv_id: str | None = None
    created_saved_id: str | None = None
    checks: dict = {}
    cleanup: dict = {"conversation_deleted": None, "saved_answer_deleted": None}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        timeout=30.0,
    ) as client:
        try:
            # 1. Account A creates uniquely tagged temporary conversation & saved answer
            r_conv_a = await client.post(
                "/api/v1/conversations",
                json={"title": marker_title, "domain": "agriculture", "language_preference": "en"},
                headers=hdrs_a,
            )
            checks["create_conv_a_status"] = r_conv_a.status_code
            if r_conv_a.status_code == 201:
                body_ca = r_conv_a.json()
                if body_ca.get("title") == marker_title and body_ca.get("id"):
                    created_conv_id = str(body_ca["id"])

            r_saved_a = await client.post(
                "/api/v1/saved-answers",
                json={
                    "title": marker_title,
                    "question": "P1.4.5 isolation probe question",
                    "answer_english": "Isolation verification placeholder record.",
                    "domain": "agriculture",
                },
                headers=hdrs_a,
            )
            checks["create_saved_a_status"] = r_saved_a.status_code
            if r_saved_a.status_code == 201:
                body_sa = r_saved_a.json()
                if body_sa.get("title") == marker_title and body_sa.get("id"):
                    created_saved_id = str(body_sa["id"])

            if not created_conv_id or not created_saved_id:
                print(json.dumps({"status": "FAIL", "reason": "Failed to create Account A probe records.", "checks": checks}, indent=2))
                return 1

            # 2. Verify Account B CANNOT read, list, or delete Account A's records
            r_b_get_conv = await client.get(f"/api/v1/conversations/{created_conv_id}", headers=hdrs_b)
            r_b_del_conv = await client.delete(f"/api/v1/conversations/{created_conv_id}", headers=hdrs_b)
            r_b_list_conv = await client.get("/api/v1/conversations", headers=hdrs_b)
            b_conv_ids = {str(x.get("id")) for x in (r_b_list_conv.json() if r_b_list_conv.status_code == 200 else [])}

            r_b_del_saved = await client.delete(f"/api/v1/saved-answers/{created_saved_id}", headers=hdrs_b)
            r_b_list_saved = await client.get("/api/v1/saved-answers", headers=hdrs_b)
            b_saved_ids = {str(x.get("id")) for x in (r_b_list_saved.json() if r_b_list_saved.status_code == 200 else [])}

            # 3. Verify Account B cannot spoof Account A's user_id on Agriculture API
            r_b_spoof = await client.post(
                "/api/v1/agriculture/ask",
                json={"question": "What helps monitor paddy?", "language": "en", "user_id": uid_a},
                headers=hdrs_b,
            )

            checks.update(
                {
                    "b_get_conv_a_status": r_b_get_conv.status_code,
                    "b_del_conv_a_status": r_b_del_conv.status_code,
                    "b_list_conv_excludes_a": created_conv_id not in b_conv_ids,
                    "b_del_saved_a_status": r_b_del_saved.status_code,
                    "b_list_saved_excludes_a": created_saved_id not in b_saved_ids,
                    "b_spoof_user_id_status": r_b_spoof.status_code,
                }
            )
        finally:
            # Cleanup ONLY positively identified records created by this script under Account A
            if created_conv_id:
                r_verify_conv = await client.get(f"/api/v1/conversations/{created_conv_id}", headers=hdrs_a)
                if r_verify_conv.status_code == 200 and r_verify_conv.json().get("title") == marker_title:
                    r_del = await client.delete(f"/api/v1/conversations/{created_conv_id}", headers=hdrs_a)
                    cleanup["conversation_deleted"] = r_del.status_code == 204
                else:
                    cleanup["conversation_deleted"] = False
            if created_saved_id:
                r_list_a = await client.get("/api/v1/saved-answers", headers=hdrs_a)
                match_a = (
                    next((x for x in r_list_a.json() if str(x.get("id")) == created_saved_id and x.get("title") == marker_title), None)
                    if r_list_a.status_code == 200
                    else None
                )
                if match_a is not None:
                    r_del_s = await client.delete(f"/api/v1/saved-answers/{created_saved_id}", headers=hdrs_a)
                    cleanup["saved_answer_deleted"] = r_del_s.status_code == 204
                else:
                    cleanup["saved_answer_deleted"] = False

    passed = (
        checks.get("b_get_conv_a_status") == 404
        and checks.get("b_del_conv_a_status") == 404
        and checks.get("b_list_conv_excludes_a") is True
        and checks.get("b_del_saved_a_status") == 404
        and checks.get("b_list_saved_excludes_a") is True
        and checks.get("b_spoof_user_id_status") == 422
        and cleanup.get("conversation_deleted") is True
        and cleanup.get("saved_answer_deleted") is True
    )
    print(
        json.dumps(
            {"status": "PASS" if passed else "FAIL", "checks": checks, "cleanup": cleanup},
            indent=2,
        )
    )
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
