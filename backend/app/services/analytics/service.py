"""Safe Pandas & NumPy dataset parsing, profiling, chart computation, and AI insight helpers."""

from dataclasses import dataclass
from datetime import date, datetime
import math
from pathlib import Path
from typing import Any

import numpy as np
import openpyxl
import pandas as pd

from app.services.ai.language_service import parse_structured_sections
from app.services.ai.prompt_manager import build_system_prompt
from app.services.ai.providers import LLMProvider, ProviderError

ALLOWED_DATASET_EXTENSIONS = (".csv", ".xlsx", ".xls")
MAX_ROWS = 50_000
MAX_COLS = 200
PREVIEW_ROWS = 20
MAX_CATEGORIES = 10
MAX_SCATTER_POINTS = 300
MAX_LINE_POINTS = 200

_XLSX_MAGIC = b"PK\x03\x04"
_XLS_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


class DatasetValidationError(Exception):
    """Raised when an uploaded dataset fails format, safety, or content checks."""


def _json_safe(value: Any) -> Any:
    """Convert NumPy/Pandas scalars, NaN/Inf, and datetimes into strict JSON-safe values."""
    if value is None:
        return None
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        num = float(value)
        return None if (math.isnan(num) or math.isinf(num)) else round(num, 6)
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return str(value) if not isinstance(value, (str, int)) else value


def validate_magic_bytes(content: bytes, extension: str) -> None:
    """Verify actual file bytes match declared dataset format."""
    if not content:
        raise DatasetValidationError("Uploaded file is empty.")
    if extension == ".xlsx":
        if not content.startswith(_XLSX_MAGIC):
            raise DatasetValidationError("File content does not match a valid .xlsx workbook.")
    elif extension == ".xls":
        if not content.startswith(_XLS_MAGIC):
            raise DatasetValidationError("File content does not match a valid .xls workbook.")
    elif extension == ".csv":
        sample = content[:4096]
        if b"\x00" in sample:
            raise DatasetValidationError("Binary content detected; uploaded file is not a valid CSV.")
    else:
        raise DatasetValidationError(
            f"Unsupported dataset extension '{extension}'. Allowed: .csv, .xlsx, .xls."
        )


def parse_dataset_file(file_path: Path, extension: str) -> pd.DataFrame:
    """Safely parse CSV, XLSX, or XLS into a DataFrame WITHOUT executing formulas."""
    ext = extension.lower()
    if ext not in ALLOWED_DATASET_EXTENSIONS:
        raise DatasetValidationError(f"Unsupported dataset format '{ext}'.")

    try:
        if ext == ".csv":
            try:
                df = pd.read_csv(
                    file_path,
                    nrows=MAX_ROWS + 1,
                    encoding="utf-8-sig",
                    low_memory=False,
                )
            except UnicodeDecodeError:
                df = pd.read_csv(
                    file_path,
                    nrows=MAX_ROWS + 1,
                    encoding="latin-1",
                    low_memory=False,
                )
        elif ext == ".xlsx":
            # read_only + data_only reads cached cell values only — never evaluates formulas
            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
            try:
                ws = wb.active
                if ws is None:
                    raise DatasetValidationError("Excel workbook has no active worksheet.")
                rows = []
                for idx, row in enumerate(ws.iter_rows(values_only=True)):
                    if idx > MAX_ROWS:
                        raise DatasetValidationError(
                            f"Dataset exceeds maximum allowed row count ({MAX_ROWS})."
                        )
                    rows.append(list(row))
            finally:
                wb.close()
            if len(rows) < 2:
                raise DatasetValidationError("Dataset must contain a header row and at least one data row.")
            headers = [
                str(col).strip() if col is not None and str(col).strip() else f"column_{i + 1}"
                for i, col in enumerate(rows[0])
            ]
            # Make duplicate header names unique
            seen: dict[str, int] = {}
            unique_headers: list[str] = []
            for h in headers:
                count = seen.get(h, 0)
                seen[h] = count + 1
                unique_headers.append(h if count == 0 else f"{h}_{count}")
            df = pd.DataFrame(rows[1:], columns=unique_headers)
        else:
            df = pd.read_excel(file_path, engine="xlrd", nrows=MAX_ROWS + 1)
    except DatasetValidationError:
        raise
    except Exception as exc:
        raise DatasetValidationError(
            f"Could not parse {ext.upper().lstrip('.')} file. Verify the file is valid and uncorrupted."
        ) from exc

    if df.empty or len(df.columns) == 0:
        raise DatasetValidationError("Dataset contains no data rows or columns.")
    if len(df) > MAX_ROWS:
        raise DatasetValidationError(f"Dataset exceeds maximum allowed row count ({MAX_ROWS}).")
    if len(df.columns) > MAX_COLS:
        raise DatasetValidationError(f"Dataset exceeds maximum allowed column count ({MAX_COLS}).")

    # Normalize column names to non-empty strings
    df.columns = [str(c).strip() or f"column_{i + 1}" for i, c in enumerate(df.columns)]
    # Drop completely empty rows
    df = df.dropna(how="all").reset_index(drop=True)
    if df.empty:
        raise DatasetValidationError("Dataset contains only empty rows.")
    return df


def _classify_column(series: pd.Series) -> str:
    if pd.api.types.is_bool_dtype(series):
        return "boolean"
    if pd.api.types.is_numeric_dtype(series):
        return "numeric"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "datetime"
    return "categorical"


def analyze_dataframe(df: pd.DataFrame) -> dict[str, Any]:
    """Compute genuine descriptive statistics, missing values, duplicates, correlations, and distributions."""
    row_count = int(len(df))
    col_count = int(len(df.columns))
    total_cells = row_count * col_count

    columns_meta: list[dict[str, Any]] = []
    numeric_cols: list[str] = []
    categorical_cols: list[str] = []
    missing_cols: list[dict[str, Any]] = []
    total_missing = 0

    for col in df.columns:
        series = df[col]
        kind = _classify_column(series)
        null_count = int(series.isna().sum())
        non_null_count = row_count - null_count
        null_pct = round((null_count / row_count) * 100, 2) if row_count > 0 else 0.0
        total_missing += null_count

        columns_meta.append(
            {
                "name": col,
                "dtype": str(series.dtype),
                "kind": kind,
                "non_null_count": non_null_count,
                "null_count": null_count,
                "null_percent": null_pct,
                "unique_count": int(series.nunique(dropna=True)),
            }
        )
        missing_cols.append(
            {
                "name": col,
                "missing_count": null_count,
                "missing_percent": null_pct,
            }
        )
        if kind == "numeric":
            numeric_cols.append(col)
        elif kind in {"categorical", "boolean"}:
            categorical_cols.append(col)

    # Preview rows (JSON-safe)
    preview_df = df.head(PREVIEW_ROWS)
    preview = [
        {col: _json_safe(row[col]) for col in df.columns}
        for _, row in preview_df.iterrows()
    ]

    # Descriptive statistics for numeric columns
    descriptive_stats: list[dict[str, Any]] = []
    for col in numeric_cols:
        s = pd.to_numeric(df[col], errors="coerce").dropna()
        if s.empty:
            continue
        descriptive_stats.append(
            {
                "column": col,
                "count": int(s.count()),
                "mean": _json_safe(s.mean()),
                "std": _json_safe(s.std(ddof=1)) if len(s) > 1 else 0.0,
                "min": _json_safe(s.min()),
                "q25": _json_safe(s.quantile(0.25)),
                "median": _json_safe(s.median()),
                "q75": _json_safe(s.quantile(0.75)),
                "max": _json_safe(s.max()),
            }
        )

    # Duplicate row detection
    dup_count = int(df.duplicated().sum())
    dup_pct = round((dup_count / row_count) * 100, 2) if row_count > 0 else 0.0

    # Numeric correlation matrix (Pearson)
    corr_cols = numeric_cols[:15]
    corr_matrix: list[list[float | None]] = []
    if len(corr_cols) >= 2:
        corr_df = df[corr_cols].apply(pd.to_numeric, errors="coerce").corr(method="pearson")
        for r_col in corr_cols:
            corr_matrix.append([_json_safe(corr_df.loc[r_col, c_col]) for c_col in corr_cols])

    # Categorical distributions (top 10 values)
    cat_distributions: list[dict[str, Any]] = []
    for col in categorical_cols[:10]:
        s = df[col].dropna().astype(str)
        non_null = int(len(s))
        if non_null == 0:
            continue
        vc = s.value_counts()
        top = vc.head(MAX_CATEGORIES)
        items = [
            {
                "label": str(label)[:60],
                "count": int(cnt),
                "percent": round((int(cnt) / non_null) * 100, 2),
            }
            for label, cnt in top.items()
        ]
        remaining = int(vc.iloc[MAX_CATEGORIES:].sum())
        if remaining > 0:
            items.append(
                {
                    "label": "Other",
                    "count": remaining,
                    "percent": round((remaining / non_null) * 100, 2),
                }
            )
        cat_distributions.append(
            {
                "column": col,
                "total_non_null": non_null,
                "unique_count": int(s.nunique()),
                "values": items,
            }
        )

    return {
        "row_count": row_count,
        "column_count": col_count,
        "preview": preview,
        "columns": columns_meta,
        "descriptive_stats": descriptive_stats,
        "missing_values": {
            "total_cells": total_cells,
            "total_missing": total_missing,
            "missing_percent": round((total_missing / total_cells) * 100, 2) if total_cells else 0.0,
            "columns": missing_cols,
        },
        "duplicates": {
            "duplicate_row_count": dup_count,
            "duplicate_percent": dup_pct,
        },
        "correlations": {
            "columns": corr_cols if len(corr_cols) >= 2 else [],
            "matrix": corr_matrix,
        },
        "categorical_distributions": cat_distributions,
    }


def build_chart_data(
    df: pd.DataFrame,
    *,
    chart_type: str,
    x_column: str | None = None,
    y_column: str | None = None,
    aggregation: str = "mean",
    bins: int = 10,
) -> dict[str, Any]:
    """Compute genuine chart series for Recharts visualizations."""
    ctype = chart_type.lower()

    if ctype == "heatmap":
        numeric_cols = [c for c in df.columns if _classify_column(df[c]) == "numeric"][:15]
        if len(numeric_cols) < 2:
            raise DatasetValidationError("Heatmap requires at least two numeric columns.")
        corr_df = df[numeric_cols].apply(pd.to_numeric, errors="coerce").corr(method="pearson")
        matrix = [
            [_json_safe(corr_df.loc[r, c]) for c in numeric_cols]
            for r in numeric_cols
        ]
        return {
            "chart_type": "heatmap",
            "x_column": None,
            "y_column": None,
            "series": [],
            "heatmap": {"columns": numeric_cols, "matrix": matrix},
        }

    if not x_column or x_column not in df.columns:
        raise DatasetValidationError("Select a valid X / primary column present in the dataset.")
    if y_column and y_column not in df.columns:
        raise DatasetValidationError("Selected Y column does not exist in the dataset.")

    if ctype == "histogram":
        s = pd.to_numeric(df[x_column], errors="coerce").dropna().to_numpy(dtype=float)
        if s.size == 0:
            raise DatasetValidationError(f"Column '{x_column}' has no numeric values for a histogram.")
        safe_bins = max(3, min(int(bins), 40))
        counts, edges = np.histogram(s, bins=safe_bins)
        series = [
            {
                "label": f"{round(float(edges[i]), 2)}–{round(float(edges[i + 1]), 2)}",
                "value": int(counts[i]),
                "bin_start": _json_safe(edges[i]),
                "bin_end": _json_safe(edges[i + 1]),
            }
            for i in range(len(counts))
        ]
        return {"chart_type": "histogram", "x_column": x_column, "y_column": None, "series": series}

    if ctype == "scatter":
        if not y_column:
            raise DatasetValidationError("Scatter plot requires both an X column and a Y column.")
        pair = pd.DataFrame(
            {
                "x": pd.to_numeric(df[x_column], errors="coerce"),
                "y": pd.to_numeric(df[y_column], errors="coerce"),
            }
        ).dropna()
        if pair.empty:
            raise DatasetValidationError("Both X and Y columns must contain numeric values.")
        if len(pair) > MAX_SCATTER_POINTS:
            pair = pair.sample(n=MAX_SCATTER_POINTS, random_state=42)
        series = [
            {"x": _json_safe(r.x), "y": _json_safe(r.y)}
            for r in pair.itertuples(index=False)
        ]
        return {"chart_type": "scatter", "x_column": x_column, "y_column": y_column, "series": series}

    if ctype == "pie":
        if y_column:
            tmp = pd.DataFrame(
                {
                    "cat": df[x_column].fillna("(Missing)").astype(str),
                    "val": pd.to_numeric(df[y_column], errors="coerce"),
                }
            ).dropna(subset=["val"])
            grouped = tmp.groupby("cat", dropna=False)["val"].sum().sort_values(ascending=False)
            grouped = grouped[grouped > 0]
            if grouped.empty:
                raise DatasetValidationError("Pie chart values must be positive numbers.")
        else:
            grouped = df[x_column].fillna("(Missing)").astype(str).value_counts()

        top = grouped.head(8)
        series = [{"label": str(k)[:40], "value": _json_safe(v)} for k, v in top.items()]
        other_sum = grouped.iloc[8:].sum()
        if other_sum > 0:
            series.append({"label": "Other", "value": _json_safe(other_sum)})
        return {"chart_type": "pie", "x_column": x_column, "y_column": y_column, "series": series}

    if ctype == "bar":
        if y_column:
            tmp = pd.DataFrame(
                {
                    "cat": df[x_column].fillna("(Missing)").astype(str),
                    "val": pd.to_numeric(df[y_column], errors="coerce"),
                }
            ).dropna(subset=["val"])
            if tmp.empty:
                raise DatasetValidationError(f"Column '{y_column}' must contain numeric values.")
            agg_fn = "sum" if aggregation == "sum" else ("median" if aggregation == "median" else "mean")
            grouped = getattr(tmp.groupby("cat")["val"], agg_fn)().sort_values(ascending=False).head(25)
        else:
            grouped = df[x_column].fillna("(Missing)").astype(str).value_counts().head(25)
        series = [{"label": str(k)[:40], "value": _json_safe(v)} for k, v in grouped.items()]
        return {"chart_type": "bar", "x_column": x_column, "y_column": y_column, "series": series}

    if ctype == "line":
        if not y_column:
            raise DatasetValidationError("Line chart requires both an X column and a Y column.")
        tmp = pd.DataFrame(
            {
                "x": df[x_column],
                "y": pd.to_numeric(df[y_column], errors="coerce"),
            }
        ).dropna(subset=["x", "y"])
        if tmp.empty:
            raise DatasetValidationError("Selected columns do not contain valid line chart pairs.")
        if len(tmp) > MAX_LINE_POINTS:
            step = max(1, len(tmp) // MAX_LINE_POINTS)
            tmp = tmp.iloc[::step].head(MAX_LINE_POINTS)
        series = [
            {"label": str(_json_safe(r.x))[:32], "value": _json_safe(r.y)}
            for r in tmp.itertuples(index=False)
        ]
        return {"chart_type": "line", "x_column": x_column, "y_column": y_column, "series": series}

    raise DatasetValidationError(
        f"Unsupported chart type '{chart_type}'. Allowed: bar, line, pie, histogram, scatter, heatmap."
    )


@dataclass(frozen=True)
class DatasetInsightsResult:
    ai_available: bool
    note: str | None
    sections: dict[str, str]
    model_name: str | None = None


async def generate_dataset_insights(
    *,
    filename: str,
    analysis: dict[str, Any],
    language_preference: str,
    question: str | None,
    llm_provider: LLMProvider | None,
) -> DatasetInsightsResult:
    """Optionally explain genuine computed dataset statistics via existing LLMProvider."""
    if llm_provider is None or not llm_provider.is_configured():
        return DatasetInsightsResult(
            ai_available=False,
            note=(
                "Statistical analysis completed using Pandas & NumPy, but AI narrative "
                "explanations are unavailable because no LLM provider key is configured in backend/.env."
            ),
            sections={},
        )

    compact_summary = {
        "filename": filename,
        "rows": analysis["row_count"],
        "columns": analysis["column_count"],
        "missing_percent": analysis["missing_values"]["missing_percent"],
        "missing_top_columns": sorted(
            [c for c in analysis["missing_values"]["columns"] if c["missing_count"] > 0],
            key=lambda x: x["missing_count"],
            reverse=True,
        )[:10],
        "duplicates": analysis["duplicates"],
        "numeric_stats": analysis["descriptive_stats"][:10],
        "correlation_columns": analysis["correlations"]["columns"],
        "correlation_matrix": analysis["correlations"]["matrix"],
    }
    user_prompt = (
        f"Dataset: {filename}\n"
        f"User question: {question or 'Summarize key patterns, data quality issues, and next steps.'}\n\n"
        f"Computed statistics (Pandas/NumPy — treat as ground truth):\n{compact_summary}\n\n"
        "Strict rules:\n"
        "- Explain ONLY what the computed statistics above support.\n"
        "- Never invent rows, trends, causes, or future forecasts.\n"
        "- Highlight missing values, duplicates, skewness, or strong correlations clearly."
    )
    system_prompt = build_system_prompt(language_preference, "analytics")
    try:
        res = await llm_provider.generate(
            system_prompt=system_prompt,
            history=[],
            user_message=user_prompt,
        )
    except ProviderError as exc:
        return DatasetInsightsResult(
            ai_available=False,
            note=f"AI explanation failed: {exc}",
            sections={},
        )

    return DatasetInsightsResult(
        ai_available=True,
        note=None,
        sections=parse_structured_sections(res.text, language_preference),
        model_name=res.model,
    )
