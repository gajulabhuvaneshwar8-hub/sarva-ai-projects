"""Phase 10 automated tests for CSV/XLSX/XLS Data Analysis, charts, safety, and isolation."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import jwt
import openpyxl
import pytest
from httpx import AsyncClient

import app.models  # noqa: F401
from app.config import Settings, get_settings
from app.database import get_db
from app.main import app
from app.models.entities import UploadedDocument, UserProfile
from app.security.rate_limit import _auth_limiter, _global_limiter
from app.services.analytics.service import (
    DatasetValidationError,
    analyze_dataframe,
    build_chart_data,
    parse_dataset_file,
    validate_magic_bytes,
)

TEST_JWT_SECRET = "phase-10-test-secret-key-at-least-32-bytes!!"


def _settings(tmp_dir: Path, **overrides) -> Settings:
    defaults = {
        "environment": "test",
        "supabase_url": "https://example-project.supabase.co",
        "supabase_anon_key": "public-key",
        "supabase_jwt_secret": TEST_JWT_SECRET,
        "supabase_jwt_audience": "authenticated",
        "upload_storage_dir": str(tmp_dir),
        "max_upload_size_mb": 5,
        "gemini_api_key": "",
        "rate_limit_per_minute": 100,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _token(sub: UUID) -> str:
    return jwt.encode(
        {
            "sub": str(sub),
            "aud": "authenticated",
            "iss": "https://example-project.supabase.co/auth/v1",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=20),
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


class _InMemoryDatasetDB:
    def __init__(self, user_id: UUID) -> None:
        self.user_id = user_id
        self.docs: dict[UUID, UploadedDocument] = {}
        now = datetime.now(timezone.utc)
        self.profile = UserProfile(
            id=user_id,
            email="analyst@example.com",
            full_name="Analyst",
            preferred_language="both",
            theme_mode="light",
            created_at=now,
            updated_at=now,
        )

    async def execute(self, stmt):
        sql = str(stmt.compile())
        params = stmt.compile().params
        res = MagicMock()
        if "FROM user_profiles" in sql:
            res.scalar_one_or_none.return_value = self.profile
        elif "FROM uploaded_documents" in sql:
            req_users = [v for k, v in params.items() if "user_id" in k and isinstance(v, UUID)]
            req_ids = [v for k, v in params.items() if k == "id_1" and isinstance(v, UUID)]
            if req_ids:
                doc = self.docs.get(req_ids[0])
                res.scalar_one_or_none.return_value = (
                    doc if doc and doc.user_id in req_users else None
                )
            else:
                res.scalars.return_value.all.return_value = [
                    d for d in self.docs.values() if d.user_id in req_users
                ]
        return res

    def add(self, obj) -> None:
        now = datetime.now(timezone.utc)
        if getattr(obj, "created_at", None) is None:
            obj.created_at = now
        if hasattr(obj, "updated_at") and getattr(obj, "updated_at", None) is None:
            obj.updated_at = now
        if isinstance(obj, UploadedDocument):
            self.docs[obj.id] = obj

    async def delete(self, obj) -> None:
        if isinstance(obj, UploadedDocument):
            self.docs.pop(obj.id, None)

    async def commit(self) -> None:
        return None

    async def refresh(self, _obj) -> None:
        return None


@pytest.fixture(autouse=True)
def _cleanup():
    _global_limiter.reset()
    _auth_limiter.reset()
    yield
    app.dependency_overrides.clear()
    _global_limiter.reset()
    _auth_limiter.reset()


def test_parse_csv_and_xlsx_missing_duplicates_and_charts(tmp_path: Path) -> None:
    csv_path = tmp_path / "sales.csv"
    csv_path.write_text(
        "region,units,revenue,active\n"
        "South,10,100.5,true\n"
        "North,20,250.0,true\n"
        "South,10,100.5,true\n"
        "West,,180.0,false\n",
        encoding="utf-8",
    )
    df = parse_dataset_file(csv_path, ".csv")
    stats = analyze_dataframe(df)
    assert stats["row_count"] == 4
    assert stats["column_count"] == 4
    assert stats["missing_values"]["total_missing"] == 1
    assert stats["duplicates"]["duplicate_row_count"] == 1
    assert len(stats["correlations"]["columns"]) == 2
    assert any(c["column"] == "region" for c in stats["categorical_distributions"])

    # All 6 chart types compute real series
    for chart_type, x_col, y_col in [
        ("bar", "region", "revenue"),
        ("line", "region", "units"),
        ("pie", "region", None),
        ("histogram", "revenue", None),
        ("scatter", "units", "revenue"),
        ("heatmap", None, None),
    ]:
        out = build_chart_data(df, chart_type=chart_type, x_column=x_col, y_column=y_col, bins=4)
        assert out["chart_type"] == chart_type
        if chart_type == "heatmap":
            assert out["heatmap"] is not None
            assert len(out["heatmap"]["columns"]) == 2
        else:
            assert len(out["series"]) > 0

    # Valid XLSX workbook with cached value & formula (formula is NOT executed)
    xlsx_path = tmp_path / "workbook.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["crop", "yield_kg", "formula_col"])
    ws.append(["Paddy", 450, "=1+1"])
    ws.append(["Cotton", 300, "=2+2"])
    wb.save(xlsx_path)
    xlsx_df = parse_dataset_file(xlsx_path, ".xlsx")
    assert len(xlsx_df) == 2
    # data_only=True returns None for unevaluated formulas — never executes them!
    assert xlsx_df["formula_col"].isna().all()


def test_invalid_magic_bytes_and_empty_dataset_rejected() -> None:
    with pytest.raises(DatasetValidationError, match="empty"):
        validate_magic_bytes(b"", ".csv")
    with pytest.raises(DatasetValidationError, match="Binary"):
        validate_magic_bytes(b"a,b\x00c", ".csv")
    with pytest.raises(DatasetValidationError, match="valid .xlsx"):
        validate_magic_bytes(b"not-a-zip-file", ".xlsx")
    with pytest.raises(DatasetValidationError, match="valid .xls"):
        validate_magic_bytes(b"not-an-ole-file", ".xls")


async def test_analytics_requires_auth_and_isolates_users(
    async_client: AsyncClient, tmp_path: Path
) -> None:
    user_a = uuid4()
    user_b = uuid4()
    db = _InMemoryDatasetDB(user_a)

    async def _db():
        yield db

    app.dependency_overrides[get_settings] = lambda: _settings(tmp_path)
    app.dependency_overrides[get_db] = _db

    assert (await async_client.get("/api/v1/analytics/datasets")).status_code == 401
    assert (
        await async_client.post(
            "/api/v1/analytics/datasets/upload",
            files={"file": ("a.csv", b"x,y\n1,2\n", "text/csv")},
        )
    ).status_code == 401

    # Invalid extension rejected
    bad_ext = await async_client.post(
        "/api/v1/analytics/datasets/upload",
        headers={"Authorization": f"Bearer {_token(user_a)}"},
        files={"file": ("malware.exe", b"MZ", "application/octet-stream")},
    )
    assert bad_ext.status_code == 422

    # Valid upload by User A
    ok_upload = await async_client.post(
        "/api/v1/analytics/datasets/upload",
        headers={"Authorization": f"Bearer {_token(user_a)}"},
        files={"file": ("crop_data.csv", b"crop,qty\nPaddy,10\nCotton,20\n", "text/csv")},
    )
    assert ok_upload.status_code == 201
    dataset_id = ok_upload.json()["dataset"]["id"]
    assert ok_upload.json()["row_count"] == 2

    # User A can request insights (honestly reports AI unavailable without key)
    ins = await async_client.post(
        f"/api/v1/analytics/datasets/{dataset_id}/insights",
        headers={"Authorization": f"Bearer {_token(user_a)}"},
        json={"language": "both"},
    )
    assert ins.status_code == 200
    assert ins.json()["ai_available"] is False

    # User B cannot read or delete User A's dataset
    assert (
        await async_client.get(
            f"/api/v1/analytics/datasets/{dataset_id}/analyze",
            headers={"Authorization": f"Bearer {_token(user_b)}"},
        )
    ).status_code == 404
    assert (
        await async_client.delete(
            f"/api/v1/analytics/datasets/{dataset_id}",
            headers={"Authorization": f"Bearer {_token(user_b)}"},
        )
    ).status_code == 404
