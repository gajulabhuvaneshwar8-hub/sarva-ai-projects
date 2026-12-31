"""Focused security and deployment-hygiene tests for SarvaAI P1.4.6 Stage B4."""

from pathlib import Path
import re
import subprocess
from unittest.mock import patch

import pytest

from app.config import Settings
from app.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[3]
TEST_SECRET = "b4-test-hs256-secret-value-at-least-32-bytes!!"


def _base_prod_kwargs(**overrides) -> dict:
    defaults = {
        "_env_file": None,
        "environment": "production",
        "cors_origins": "https://app.sarvaai.example",
        "supabase_url": "https://auth.sarvaai.example",
        "supabase_jwt_secret": TEST_SECRET,
        "database_url": "postgresql+asyncpg://prod_user:S3cure-NonDefault-Pass!@db.sarvaai.example:5432/sarvaai",
        "database_sync_url": "postgresql+psycopg://prod_user:S3cure-NonDefault-Pass!@db.sarvaai.example:5432/sarvaai",
    }
    defaults.update(overrides)
    return defaults


def test_b4_prod_rejects_default_dev_database_password_and_preserves_valid() -> None:
    # 1. Plain default password rejected in DATABASE_URL (and never leaks password or host in error)
    bad_async = Settings(
        **_base_prod_kwargs(
            database_url="postgresql+asyncpg://sarvaai:sarvaai_dev_password@db.internal:5432/sarvaai",
        )
    )
    with patch("app.main.get_settings", return_value=bad_async):
        with pytest.raises(ValueError) as exc_info:
            create_app()
    msg = str(exc_info.value)
    assert "DATABASE_URL" in msg
    assert "sarvaai_dev_password" not in msg
    assert "db.internal" not in msg

    # 2. Plain default password rejected in DATABASE_SYNC_URL
    bad_sync = Settings(
        **_base_prod_kwargs(
            database_sync_url="postgresql+psycopg://sarvaai:sarvaai_dev_password@db.internal:5432/sarvaai",
        )
    )
    with patch("app.main.get_settings", return_value=bad_sync):
        with pytest.raises(ValueError) as sync_exc:
            create_app()
    assert "DATABASE_SYNC_URL" in str(sync_exc.value)
    assert "sarvaai_dev_password" not in str(sync_exc.value)

    # 3. URL-encoded default password rejected cleanly
    encoded_pw = "sarvaai%5Fdev%5Fpassword"
    bad_encoded = Settings(
        **_base_prod_kwargs(
            database_url=f"postgresql+asyncpg://sarvaai:{encoded_pw}@db.internal:5432/sarvaai",
        )
    )
    with pytest.raises(ValueError, match="DATABASE_URL"):
        bad_encoded.validate_production_security()

    # 4. Double-checked URL-encoded (%255F -> %5F -> _) not crashing; invalid URL rejected without leaking
    malformed = Settings(**_base_prod_kwargs(database_url="not-a-valid-url://[::bad"))
    with pytest.raises(ValueError) as mal_exc:
        malformed.validate_production_security()
    assert "DATABASE_URL" in str(mal_exc.value)
    assert "bad" not in str(mal_exc.value)

    # 5. Valid non-default production DB configuration succeeds
    valid_prod = Settings(**_base_prod_kwargs())
    with patch("app.main.get_settings", return_value=valid_prod):
        assert create_app() is not None

    # 6. Development and test environments remain compatible with default dev password
    for env_name in ("development", "test"):
        dev_settings = Settings(
            _env_file=None,
            environment=env_name,
            database_url="postgresql+asyncpg://sarvaai:sarvaai_dev_password@localhost:5432/sarvaai",
            database_sync_url="postgresql+psycopg://sarvaai:sarvaai_dev_password@localhost:5432/sarvaai",
        )
        dev_settings.validate_production_security()


def test_b4_env_example_documents_all_settings_fields_and_fixes_drift() -> None:
    env_example_path = REPO_ROOT / "backend" / ".env.example"
    content = env_example_path.read_text(encoding="utf-8")

    # No UTF-8 mojibake
    assert "â€”" not in content

    # Correct psycopg3 sync driver scheme and anthropic provider option
    assert "DATABASE_SYNC_URL=postgresql+psycopg://" in content
    assert "anthropic" in content.lower()

    # Parse declared keys (KEY=...)
    documented_keys: set[str] = set()
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.match(r"^([A-Z][A-Z0-9_]*)=", line)
        if match:
            documented_keys.add(match.group(1))

    expected_keys = {name.upper() for name in Settings.model_fields}
    missing = sorted(expected_keys - documented_keys)
    assert not missing, f"Missing keys in backend/.env.example: {missing}"


def test_b4_docker_compose_postgres_bound_to_loopback_only() -> None:
    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    port_lines = [
        line.strip()
        for line in compose.splitlines()
        if re.match(r"^\s*-\s*['\"]?.*:5432['\"]?\s*$", line)
    ]
    assert port_lines, "Expected a PostgreSQL port mapping in docker-compose.yml"
    for mapping in port_lines:
        assert "127.0.0.1:" in mapping, f"PostgreSQL port is not bound to loopback: {mapping}"


def test_b4_dockerfiles_non_root_no_pip_upgrade_and_sandbox_healthcheck() -> None:
    backend_df = (REPO_ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert "USER sarvaai" in backend_df
    assert "pip install --upgrade pip" not in backend_df
    assert "HEALTHCHECK" in backend_df
    assert "http://127.0.0.1:8000/api/v1/health" in backend_df

    sandbox_df = (REPO_ROOT / "sandbox_service" / "Dockerfile").read_text(encoding="utf-8")
    assert "USER 10002:10002" in sandbox_df
    assert "HEALTHCHECK" in sandbox_df
    assert "http://127.0.0.1:8080/health" in sandbox_df
    assert "urllib.request" in sandbox_df


def test_b4_gitignore_protects_review_zips_and_preserves_secret_rules() -> None:
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    non_comment_lines = [
        line.strip()
        for line in gitignore.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert "sarvaai_*_review.zip" in non_comment_lines
    assert ".env*" in non_comment_lines
    assert "!.env.example" in non_comment_lines
    assert len(non_comment_lines) == len(set(non_comment_lines)), "Duplicate entries in .gitignore"

    # Verify Git itself ignores sarvaai_p14_review.zip via git check-ignore
    result = subprocess.run(
        ["git", "check-ignore", "-q", "sarvaai_p14_review.zip"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, "Expected git check-ignore to match sarvaai_p14_review.zip"
