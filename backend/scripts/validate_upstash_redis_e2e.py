r"""Explicitly opt-in live Upstash Redis REST rate-limit validation for SarvaAI.

Usage:
    $env:SARVAAI_RUN_LIVE_REDIS_E2E = "1"
    backend\.venv\Scripts\python.exe backend\scripts\validate_upstash_redis_e2e.py

Safety guarantees:
- NEVER prints REDIS_REST_URL, REDIS_REST_TOKEN, or Authorization headers.
- Uses an ephemeral unique test key prefix with a short TTL (3 seconds) so no stale state remains.
- Reports BLOCKED (exit 0 with JSON status='BLOCKED') when Redis credentials are missing.
"""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys
import time
from uuid import uuid4

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.config import Settings, get_settings
from app.security.rate_limit import UpstashRestRateLimiter, enforce_rate_limit, reset_rate_limit_state
from fastapi import HTTPException
from types import SimpleNamespace


def main() -> int:
    if os.environ.get("SARVAAI_RUN_LIVE_REDIS_E2E") != "1":
        print(
            json.dumps(
                {
                    "status": "NOT TESTED",
                    "reason": "Set SARVAAI_RUN_LIVE_REDIS_E2E=1 to opt in to live Upstash Redis validation.",
                },
                indent=2,
            )
        )
        return 2

    settings = get_settings()
    rest_url = settings.redis_rest_url.get_secret_value().strip()
    rest_token = settings.redis_rest_token.get_secret_value().strip()
    missing = []
    if not rest_url:
        missing.append("REDIS_REST_URL")
    if not rest_token:
        missing.append("REDIS_REST_TOKEN")
    if missing:
        print(
            json.dumps(
                {
                    "status": "BLOCKED",
                    "reason": "Required Upstash Redis REST configuration missing.",
                    "missing_env_vars": missing,
                },
                indent=2,
            )
        )
        return 0

    key = f"p144-probe:{uuid4().hex}"
    window_seconds = 3
    limit = 3
    limiter = UpstashRestRateLimiter(
        rest_url=rest_url,
        rest_token=rest_token,
        window_seconds=window_seconds,
        timeout_seconds=3.0,
    )

    checks: dict = {}
    try:
        # 1. Fixed-window enforcement + concurrency
        def _hit(_: int) -> bool:
            allowed, _ = limiter.check(key, max_requests=limit)
            return allowed

        with ThreadPoolExecutor(max_workers=8) as pool:
            outcomes = list(pool.map(_hit, range(8)))
        allowed_count = sum(1 for ok in outcomes if ok)
        blocked_count = sum(1 for ok in outcomes if not ok)
        checks["concurrent_allowed"] = allowed_count
        checks["concurrent_blocked"] = blocked_count

        # 2. Retry-After check while window active
        allowed_extra, retry_after = limiter.check(key, max_requests=limit)
        checks["extra_blocked"] = not allowed_extra
        checks["retry_after_positive"] = retry_after > 0

        # 3. Window expiry check
        time.sleep(window_seconds + 0.5)
        allowed_after_expiry, _ = limiter.check(key, max_requests=limit)
        checks["allowed_after_expiry"] = allowed_after_expiry

        # 4. Production fail-closed check against unreachable Redis endpoint
        reset_rate_limit_state()
        prod_bad = Settings(
            _env_file=None,
            environment="production",
            redis_rest_url="http://127.0.0.1:9",
            redis_rest_token="dummy-probe-token",
            redis_rate_limit_timeout_seconds=0.5,
            rate_limit_fail_closed_in_production=True,
        )
        fake_req = SimpleNamespace(
            state=SimpleNamespace(user_id=f"probe-{uuid4().hex}"),
            headers={},
            client=SimpleNamespace(host="127.0.0.1"),
        )
        fail_closed_status = None
        try:
            enforce_rate_limit(fake_req, prod_bad, scope="agriculture")
        except HTTPException as exc:
            fail_closed_status = exc.status_code
        checks["prod_fail_closed_status"] = fail_closed_status

        passed = (
            allowed_count == limit
            and blocked_count == 8 - limit
            and (not allowed_extra)
            and retry_after > 0
            and allowed_after_expiry
            and fail_closed_status == 503
        )
        print(json.dumps({"status": "PASS" if passed else "FAIL", "checks": checks}, indent=2))
        return 0 if passed else 1
    except Exception as exc:
        print(
            json.dumps(
                {
                    "status": "FAIL",
                    "reason": f"Live Redis validation error ({type(exc).__name__}).",
                    "checks": checks,
                },
                indent=2,
            )
        )
        return 1
    finally:
        reset_rate_limit_state()


if __name__ == "__main__":
    raise SystemExit(main())
