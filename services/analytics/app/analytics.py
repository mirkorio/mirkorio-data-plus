from __future__ import annotations

from collections.abc import Mapping
from io import BytesIO
import math
import re
from typing import Any
from zipfile import BadZipFile, ZipFile

import numpy as np
import pandas as pd

MAX_UPLOAD_BYTES = 100 * 1024 * 1024
MAX_UNCOMPRESSED_XLSX_BYTES = 100 * 1024 * 1024
MAX_ROWS = 50_000
MAX_COLUMNS = 100
MAX_FRAME_MEMORY_BYTES = 64 * 1024 * 1024
MAX_PREVIEW_ROWS = 8
MAX_TREND_METRICS = 5
MAX_GROUPED_METRICS = 5
MAX_GROUPED_DIMENSIONS = 8
MAX_GROUPS_PER_DIMENSION = 8
MAX_TIME_SERIES_PERIODS = 24
MAX_AI_GROUPED_EVIDENCE = 14
MAX_AI_GROUPS_PER_DIMENSION = 5
MAX_AI_TIME_SERIES_POINTS = 12
MAX_CHARTS = 15
MAX_FILTER_COLUMNS = 8
MAX_FILTER_VALUES = 100
MAX_FILTER_VALUE_LENGTH = 200
MAX_DATA_PAGE_SIZE = 100


class DatasetError(ValueError):
    pass


def load_dataset(data: bytes, filename: str) -> pd.DataFrame:
    if not data:
        raise DatasetError("The uploaded file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise DatasetError("Files must be 100 MB or smaller.")

    extension = filename.lower().rsplit(".", maxsplit=1)[-1] if "." in filename else ""
    try:
        if extension == "csv":
            frame = pd.read_csv(BytesIO(data), nrows=MAX_ROWS + 1, low_memory=False)
        elif extension == "xlsx":
            with ZipFile(BytesIO(data)) as archive:
                expanded_size = sum(entry.file_size for entry in archive.infolist())
                if expanded_size > MAX_UNCOMPRESSED_XLSX_BYTES:
                    raise DatasetError("The expanded Excel workbook is too large to process.")
            frame = pd.read_excel(BytesIO(data), engine="openpyxl", nrows=MAX_ROWS + 1)
        else:
            raise DatasetError("Upload a CSV or XLSX file.")
    except DatasetError:
        raise
    except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError, BadZipFile, OSError, ValueError) as error:
        raise DatasetError("We couldn't read this file. Check that it is a valid CSV or XLSX workbook.") from error

    if len(frame) > MAX_ROWS:
        raise DatasetError(f"Files can contain at most {MAX_ROWS:,} rows.")
    if frame.shape[1] > MAX_COLUMNS:
        raise DatasetError(f"Files can contain at most {MAX_COLUMNS} columns.")
    if frame.empty or frame.shape[1] == 0:
        raise DatasetError("The file doesn't contain any data rows and columns.")

    frame.columns = _normalize_column_names(frame.columns)
    frame = frame.replace([np.inf, -np.inf], np.nan)
    if int(frame.memory_usage(index=True, deep=True).sum()) > MAX_FRAME_MEMORY_BYTES:
        raise DatasetError("This dataset expands beyond the 64 MB processing limit.")
    return frame


def _normalize_column_names(columns: pd.Index) -> list[str]:
    names: list[str] = []
    seen: dict[str, int] = {}
    for index, value in enumerate(columns, start=1):
        base = str(value).strip() or f"Column {index}"
        occurrence = seen.get(base, 0)
        seen[base] = occurrence + 1
        names.append(base if occurrence == 0 else f"{base}_{occurrence + 1}")
    return names


def profile_dataset(frame: pd.DataFrame) -> dict[str, Any]:
    row_count, column_count = frame.shape
    duplicate_rows = int(frame.duplicated().sum())
    columns: list[dict[str, Any]] = []
    numeric_columns: list[str] = []
    date_columns: list[str] = []
    categorical_columns: list[str] = []
    total_missing = int(frame.isna().sum().sum())
    outlier_cells = 0

    for name in frame.columns:
        series = frame[name]
        missing = int(series.isna().sum())
        unique = int(series.nunique(dropna=True))
        column_type = _column_type(series)
        identifier = _is_identifier_column(str(name), column_type, row_count, unique)
        role = "identifier" if identifier else "dimension" if column_type in ("category", "date", "text") else "metric"
        column: dict[str, Any] = {
            "name": str(name),
            "type": column_type,
            "missing": missing,
            "unique": unique,
            "role": role,
        }

        if column_type == "number":
            numeric_columns.append(str(name))
            numeric = pd.to_numeric(series, errors="coerce").dropna()
            if not identifier and not numeric.empty:
                column["statistics"] = _numeric_statistics(numeric)
                first_quartile, third_quartile = numeric.quantile([0.25, 0.75])
                interquartile_range = third_quartile - first_quartile
                if interquartile_range > 0:
                    outliers = int(((numeric < first_quartile - 1.5 * interquartile_range) | (numeric > third_quartile + 1.5 * interquartile_range)).sum())
                else:
                    outliers = 0
                column["outliers"] = outliers
                outlier_cells += outliers
            else:
                column["outliers"] = 0
        elif column_type == "date":
            date_columns.append(str(name))
            dates = pd.to_datetime(series, errors="coerce", utc=True).dropna()
            if not dates.empty:
                column["statistics"] = {"earliest": dates.min().isoformat(), "latest": dates.max().isoformat()}
        elif column_type in ("category", "boolean") and not identifier:
            categorical_columns.append(str(name))
            column["top_values"] = _top_values(series)
        columns.append(column)

    missing_rate = total_missing / max(row_count * column_count, 1)
    duplicate_rate = duplicate_rows / max(row_count, 1)
    quality_score = max(0, round(100 - (missing_rate * 55) - (duplicate_rate * 35)))
    return {
        "row_count": row_count,
        "column_count": column_count,
        "duplicate_rows": duplicate_rows,
        "missing_cells": total_missing,
        "outlier_cells": outlier_cells,
        "quality_score": quality_score,
        "columns": columns,
        "numeric_columns": numeric_columns,
        "date_columns": date_columns,
        "categorical_columns": categorical_columns,
    }


def _is_identifier_column(name: str, column_type: str, row_count: int, unique: int) -> bool:
    if column_type == "date":
        return False
    tokens = set(re.findall(r"[a-z0-9]+", name.casefold()))
    if tokens & {"id", "uuid", "identifier", "index", "key", "code"}:
        return True
    if column_type == "number" and name.casefold().startswith(("unnamed:", "column ")) and row_count >= 10 and unique / row_count >= 0.95:
        return True
    if tokens & {"number", "no", "num"} and tokens & {"order", "transaction", "invoice", "account", "record", "row"}:
        return True
    return column_type != "number" and row_count >= 10 and unique / row_count >= 0.95


def _column_type(series: pd.Series) -> str:
    if pd.api.types.is_bool_dtype(series):
        return "boolean"
    if pd.api.types.is_numeric_dtype(series):
        return "number"
    non_null = series.dropna()
    if non_null.empty:
        return "text"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "date"
    if pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series):
        sample = non_null.astype(str).head(200)
        parsed_dates = pd.to_datetime(sample, errors="coerce", utc=True, format="mixed")
        if len(sample) and parsed_dates.notna().mean() >= 0.85:
            return "date"
        distinct_ratio = non_null.nunique() / len(non_null)
        if distinct_ratio <= 0.2 or non_null.nunique() <= 20:
            return "category"
    return "text"


def _numeric_statistics(values: pd.Series) -> dict[str, float | int]:
    return {
        "sum": _rounded(values.sum()),
        "mean": _rounded(values.mean()),
        "median": _rounded(values.median()),
        "standard_deviation": _rounded(values.std(ddof=1) if len(values) > 1 else 0),
        "minimum": _rounded(values.min()),
        "maximum": _rounded(values.max()),
        "p25": _rounded(values.quantile(0.25)),
        "p75": _rounded(values.quantile(0.75)),
        "count": int(values.count()),
    }


def _top_values(series: pd.Series, limit: int = 5) -> list[dict[str, Any]]:
    counts = series.dropna().astype(str).value_counts().head(limit)
    return [{"value": value[:100], "count": int(count)} for value, count in counts.items()]


def _rounded(value: Any) -> float:
    number = float(value)
    return round(number, 4) if math.isfinite(number) else 0.0


def make_cleaning_actions(frame: pd.DataFrame) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    actions: list[dict[str, Any]] = []
    action_map: dict[str, dict[str, Any]] = {}
    duplicate_count = int(frame.duplicated().sum())
    if duplicate_count:
        action = {
            "id": "remove_duplicates",
            "label": "Remove duplicate rows",
            "records_affected": duplicate_count,
            "description": f"Remove {duplicate_count:,} exact duplicate row(s).",
        }
        actions.append(action)
        action_map[action["id"]] = {"kind": "remove_duplicates"}

    for index, name in enumerate(frame.columns):
        series = frame[name]
        missing = int(series.isna().sum())
        if not missing:
            continue
        if series.isna().all():
            action_id = f"drop_empty_{index}"
            action = {
                "id": action_id,
                "label": f"Drop empty column: {name}",
                "records_affected": missing,
                "description": f"Remove '{name}' because it contains no values.",
            }
            action_map[action_id] = {"kind": "drop_column", "column": name}
        else:
            action_id = f"fill_missing_{index}"
            strategy = "median" if pd.api.types.is_numeric_dtype(series) else "most common value"
            action = {
                "id": action_id,
                "label": f"Fill missing values in {name}",
                "records_affected": missing,
                "description": f"Fill {missing:,} missing value(s) in '{name}' using the {strategy}.",
            }
            action_map[action_id] = {"kind": "fill_missing", "column": name}
        actions.append(action)
    return actions, action_map


def apply_cleaning_actions(
    frame: pd.DataFrame,
    selected_ids: list[str],
    action_map: Mapping[str, Mapping[str, Any]],
) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    if set(selected_ids) - set(action_map):
        raise DatasetError("The cleaning selection is invalid. Upload the dataset again and retry.")

    cleaned = frame.copy()
    applied: list[dict[str, Any]] = []
    selected = set(selected_ids)
    for action_id in action_map:
        if action_id not in selected:
            continue
        action = action_map[action_id]
        kind = action["kind"]
        if kind == "remove_duplicates":
            before = len(cleaned)
            cleaned = cleaned.drop_duplicates()
            applied.append({"id": action_id, "rows_removed": before - len(cleaned)})
        elif kind == "drop_column":
            column = action["column"]
            if column not in cleaned.columns or not cleaned[column].isna().all():
                raise DatasetError("The dataset changed. Upload it again before applying this cleaning action.")
            cleaned = cleaned.drop(columns=[column])
            applied.append({"id": action_id, "column": column})
        elif kind == "fill_missing":
            column = action["column"]
            if column not in cleaned.columns:
                raise DatasetError("The dataset changed. Upload it again before applying this cleaning action.")
            series = cleaned[column]
            if pd.api.types.is_numeric_dtype(series):
                replacement = series.median()
                if pd.isna(replacement):
                    raise DatasetError(f"Couldn't safely fill missing values in '{column}'.")
            else:
                modes = series.mode(dropna=True)
                replacement = modes.iloc[0] if not modes.empty else "Unknown"
            count = int(series.isna().sum())
            cleaned[column] = series.fillna(replacement)
            applied.append({"id": action_id, "column": column, "values_filled": count})
    return cleaned, applied


def preview_rows(frame: pd.DataFrame) -> list[dict[str, Any]]:
    return [_safe_record(record) for record in frame.head(MAX_PREVIEW_ROWS).to_dict(orient="records")]


def dataset_page(frame: pd.DataFrame, page: int, page_size: int) -> dict[str, Any]:
    if page < 1:
        raise DatasetError("Page numbers start at 1.")
    if page_size < 1 or page_size > MAX_DATA_PAGE_SIZE:
        raise DatasetError(f"Page size must be between 1 and {MAX_DATA_PAGE_SIZE}.")
    total_rows = len(frame)
    total_pages = max(1, math.ceil(total_rows / page_size))
    if page > total_pages:
        raise DatasetError(f"Page exceeds the available data ({total_pages} pages).")
    start = (page - 1) * page_size
    records = frame.iloc[start:start + page_size].to_dict(orient="records")
    return {
        "columns": [str(column) for column in frame.columns],
        "rows": [_safe_record(record) for record in records],
        "page": page,
        "page_size": page_size,
        "total_rows": total_rows,
        "total_pages": total_pages,
    }


def _column_tokens(value: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", value.casefold()))


def _rank_columns(
    columns: list[str],
    objective: str,
    priorities: Mapping[str, int],
) -> list[str]:
    objective_tokens = _column_tokens(objective)
    positions = {name: index for index, name in enumerate(columns)}

    def score(name: str) -> int:
        tokens = _column_tokens(name)
        base_score = max((priorities.get(token, 0) for token in tokens), default=0)
        return base_score + min(60, 20 * len(tokens & objective_tokens))

    return sorted(columns, key=lambda name: (-score(name), positions[name]))


def _rank_metric_columns(columns: list[str], objective: str) -> list[str]:
    objective_tokens = _column_tokens(objective)
    positions = {name: index for index, name in enumerate(columns)}
    priorities = {
        "revenue": 100,
        "sales": 100,
        "turnover": 95,
        "profit": 90,
        "earnings": 85,
        "income": 85,
        "margin": 80,
        "quantity": 70,
        "units": 70,
        "volume": 65,
        "amount": 60,
        "cost": 55,
        "spend": 55,
        "expense": 55,
        "price": 45,
    }
    concepts = (
        {"sales", "revenue", "turnover"},
        {"profit", "earnings", "income", "margin"},
    )

    def score(name: str) -> int:
        tokens = _column_tokens(name)
        priority = max((priorities.get(token, 0) for token in tokens), default=0)
        priority += 30 * sum(bool(tokens & concept and objective_tokens & concept) for concept in concepts)
        priority += min(60, 20 * len(tokens & objective_tokens))
        return priority

    return sorted(columns, key=lambda name: (-score(name), positions[name]))


def _rank_dimension_columns(columns: list[str], objective: str) -> list[str]:
    return _rank_columns(columns, objective, {
        "region": 100,
        "territory": 90,
        "country": 90,
        "state": 85,
        "city": 80,
        "product": 95,
        "segment": 90,
        "customer": 85,
        "channel": 80,
        "store": 75,
        "category": 75,
        "department": 70,
        "class": 65,
    })


def _rank_date_columns(columns: list[str], objective: str) -> list[str]:
    return _rank_columns(columns, objective, {
        "date": 100,
        "timestamp": 95,
        "period": 80,
        "time": 75,
        "order": 25,
        "transaction": 30,
        "created": 20,
    })


def _business_aggregation(metric: str) -> str:
    tokens = _column_tokens(metric)
    non_additive = {"price", "rate", "ratio", "margin", "percent", "percentage", "average", "avg", "score", "rating"}
    return "mean" if tokens & non_additive else "sum"


def _period_frequency(dates: pd.Series) -> tuple[str, str]:
    valid_dates = dates.dropna()
    span_days = int((valid_dates.max() - valid_dates.min()).days) if len(valid_dates) else 0
    if span_days <= 45:
        return "D", "Day"
    if span_days <= 180:
        return "W", "Week"
    if span_days <= 3 * 365:
        return "M", "Month"
    return "Q", "Quarter"


def _period_label(period: pd.Period, frequency: str) -> str:
    if frequency == "D":
        return period.strftime("%Y-%m-%d")
    if frequency == "W":
        return period.start_time.strftime("%Y-%m-%d")
    if frequency == "Q":
        return f"{period.year}-Q{period.quarter}"
    return str(period)


def _time_series_evidence(
    frame: pd.DataFrame,
    date_column: str | None,
    metric_columns: list[str],
) -> list[dict[str, Any]]:
    if date_column is None or date_column not in frame.columns:
        return []
    dates = pd.to_datetime(frame[date_column], errors="coerce", utc=True, format="mixed").dt.tz_convert(None)
    frequency, frequency_label = _period_frequency(dates)
    periods = dates.dt.to_period(frequency)
    series: list[dict[str, Any]] = []
    for metric in metric_columns[:MAX_TREND_METRICS]:
        values = pd.to_numeric(frame[metric], errors="coerce")
        temporal = pd.DataFrame({"period": periods, "value": values}).dropna()
        if temporal.empty:
            continue
        grouped = temporal.groupby("period", sort=True)["value"].agg(["sum", "mean", "count"]).tail(MAX_TIME_SERIES_PERIODS)
        aggregation = _business_aggregation(metric)
        series.append({
            "date_column": date_column,
            "metric": metric,
            "aggregation": aggregation,
            "frequency": frequency,
            "frequency_label": frequency_label,
            "points": [
                {
                    "period": _period_label(period, frequency),
                    "sum": _rounded(row["sum"]),
                    "mean": _rounded(row["mean"]),
                    "count": int(row["count"]),
                }
                for period, row in grouped.iterrows()
            ],
        })
    return series


def dashboard_filter_options(frame: pd.DataFrame) -> dict[str, list[dict[str, Any]]]:
    profile = profile_dataset(frame)
    date_filters: list[dict[str, Any]] = []
    category_filters: list[dict[str, Any]] = []

    for column in profile["columns"]:
        name = column["name"]
        if column["role"] != "dimension":
            continue
        if column["type"] == "date":
            dates = pd.to_datetime(frame[name], errors="coerce", utc=True, format="mixed").dropna()
            if not dates.empty:
                date_filters.append({
                    "column": name,
                    "minimum": dates.min().date().isoformat(),
                    "maximum": dates.max().date().isoformat(),
                })
        elif column["type"] in ("category", "boolean"):
            values = frame[name].dropna().astype(str).unique()
            if len(values) > MAX_FILTER_VALUES or any(len(value) > MAX_FILTER_VALUE_LENGTH for value in values):
                continue
            category_filters.append({
                "column": name,
                "values": sorted(values.tolist(), key=str.casefold),
            })

    return {
        "dates": date_filters[:MAX_FILTER_COLUMNS],
        "categories": category_filters[:MAX_FILTER_COLUMNS],
    }


def apply_dashboard_filters(
    frame: pd.DataFrame,
    date_ranges: Mapping[str, Mapping[str, str | None]],
    categories: Mapping[str, list[str]],
    filter_options: Mapping[str, list[dict[str, Any]]] | None = None,
) -> pd.DataFrame:
    options = filter_options if filter_options is not None else dashboard_filter_options(frame)
    date_columns = {item["column"] for item in options["dates"]}
    category_values = {item["column"]: set(item["values"]) for item in options["categories"]}
    mask = pd.Series(True, index=frame.index)

    for column, bounds in date_ranges.items():
        if column not in date_columns:
            raise DatasetError(f"Date filtering is not available for '{column}'.")
        start = bounds.get("start")
        end = bounds.get("end")
        if start is not None and end is not None and start > end:
            raise DatasetError(f"The start date must be on or before the end date for '{column}'.")
        if start is None and end is None:
            continue
        dates = pd.to_datetime(frame[column], errors="coerce", utc=True, format="mixed").dt.strftime("%Y-%m-%d")
        if start is not None:
            mask &= dates >= start
        if end is not None:
            mask &= dates <= end

    for column, selected_values in categories.items():
        if column not in category_values:
            raise DatasetError(f"Category filtering is not available for '{column}'.")
        if len(selected_values) > MAX_FILTER_VALUES:
            raise DatasetError(f"Choose no more than {MAX_FILTER_VALUES} values for '{column}'.")
        allowed_values = category_values[column]
        if any(value not in allowed_values for value in selected_values):
            raise DatasetError(f"One or more selected values are not available for '{column}'.")
        if selected_values:
            mask &= frame[column].astype(str).isin(selected_values)

    return frame.loc[mask].copy()


def analyze_dataset(
    frame: pd.DataFrame,
    profile: Mapping[str, Any],
    applied_actions: list[dict[str, Any]],
    objective: str = "",
    filter_options: Mapping[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    roles = {column["name"]: column["role"] for column in profile["columns"]}
    numeric_columns = [name for name in profile["numeric_columns"] if name in frame.columns and roles.get(name) != "identifier"]
    date_columns = [name for name in profile["date_columns"] if name in frame.columns]
    category_columns = [
        name for name in profile["categorical_columns"] if name in frame.columns and roles.get(name) != "identifier"
    ]
    ranked_metrics = _rank_metric_columns(numeric_columns, objective)
    ranked_dates = _rank_date_columns(date_columns, objective)
    ranked_dimensions = _rank_dimension_columns(category_columns, objective)

    numeric_summary: dict[str, Any] = {}
    for name in ranked_metrics:
        values = pd.to_numeric(frame[name], errors="coerce").dropna()
        if not values.empty:
            summary = _numeric_statistics(values)
            aggregation = _business_aggregation(name)
            summary["aggregation"] = aggregation
            summary["aggregate_value"] = summary[aggregation]
            numeric_summary[name] = summary

    categorical_summary = {
        name: _top_values(frame[name], limit=10)
        for name in ranked_dimensions[:MAX_GROUPED_DIMENSIONS]
    }
    time_series = _time_series_evidence(frame, ranked_dates[0] if ranked_dates else None, ranked_metrics)
    grouped_evidence = _grouped_evidence(
        frame,
        ranked_metrics[:MAX_GROUPED_METRICS],
        ranked_dimensions[:MAX_GROUPED_DIMENSIONS],
    )
    charts = _make_charts(frame, time_series, grouped_evidence, ranked_metrics, ranked_dimensions)
    return {
        "row_count": len(frame),
        "column_count": len(frame.columns),
        "numeric_summary": numeric_summary,
        "categorical_summary": categorical_summary,
        "time_series": time_series,
        "charts": charts,
        "filter_options": filter_options if filter_options is not None else dashboard_filter_options(frame),
        "methodology": calculation_methodology(),
        "grouped_evidence": grouped_evidence,
        "cleaning_applied": applied_actions,
        "profile": profile_dataset(frame),
    }


def calculation_methodology() -> dict[str, dict[str, str]]:
    return {
        "row_count": {
            "label": "Rows analyzed",
            "explanation": "Number of dataset rows remaining after the selected cleaning actions and dashboard filters.",
            "formula": "COUNT(rows)",
        },
        "measure_count": {
            "label": "Measures found",
            "explanation": "Count of numeric columns classified as measures; identifier columns are excluded.",
            "formula": "COUNT(numeric columns where role = measure)",
        },
        "trend_count": {
            "label": "Date trends",
            "explanation": "Count of computed date-and-measure time series with at least one valid date and numeric value.",
            "formula": "COUNT(valid (date column, measure) time series)",
        },
        "quality_score": {
            "label": "Data quality score",
            "explanation": "A 0–100 score that subtracts a weighted penalty for missing cells and duplicate rows. It is a heuristic, not a statistical confidence score.",
            "formula": "MAX(0, ROUND(100 - 55 × missing_cells/(rows × columns) - 35 × duplicate_rows/rows))",
        },
        "duplicates": {
            "label": "Duplicate rows",
            "explanation": "Number of rows whose values exactly match an earlier row across all columns.",
            "formula": "COUNT(rows) - COUNT(DISTINCT complete rows)",
        },
        "missing_cells": {
            "label": "Missing cells",
            "explanation": "Number of blank or null cells across all rows and columns.",
            "formula": "SUM(column missing-value counts)",
        },
        "outliers": {
            "label": "Potential outliers",
            "explanation": "Numeric values beyond 1.5 times the interquartile range below the first quartile or above the third quartile.",
            "formula": "x < Q1 - 1.5 × (Q3 - Q1) OR x > Q3 + 1.5 × (Q3 - Q1)",
        },
        "numeric_summary": {
            "label": "Numeric summary",
            "explanation": "Numeric statistics use non-missing values. Standard deviation is the sample standard deviation; quartiles use pandas' linear interpolation.",
            "formula": "SUM(x), MEAN(x)=SUM(x)/COUNT(x), MEDIAN(x), SAMPLE_STDDEV(x), MIN(x), MAX(x), Q25(x), Q75(x)",
        },
        "grouped_summary": {
            "label": "Grouped summary",
            "explanation": "Rows are partitioned by the selected category or date period, then the selected metric is aggregated inside each group.",
            "formula": "GROUP BY dimension; SUM(metric), MEAN(metric), or COUNT(non-null metric values)",
        },
        "date_rollup": {
            "label": "Date trend",
            "explanation": "Valid dates are grouped into a day, week, month, or quarter based on the observed date span; each bucket uses the selected metric aggregation.",
            "formula": "GROUP BY period(date); SUM(metric), MEAN(metric), or COUNT(non-null metric values)",
        },
    }


def _make_charts(
    frame: pd.DataFrame,
    time_series: list[dict[str, Any]],
    grouped_evidence: list[dict[str, Any]],
    metric_columns: list[str],
    category_columns: list[str],
) -> list[dict[str, Any]]:
    charts: list[dict[str, Any]] = []
    for summary in time_series:
        charts.append({
            "type": "line",
            "title": f"{'Total' if summary['aggregation'] == 'sum' else 'Average'} {summary['metric']} by {summary['frequency_label']}",
            "aggregation": summary["aggregation"],
            "x_key": "period",
            "data": [
                {"period": point["period"], "value": point[summary['aggregation']]}
                for point in summary["points"]
            ],
        })

    grouped_lookup = {
        (item["dimension"], item["metric"]): item["top_groups"]
        for item in grouped_evidence
    }
    for metric in metric_columns[:2]:
        for dimension in category_columns[:MAX_GROUPED_DIMENSIONS]:
            groups = grouped_lookup.get((dimension, metric), [])
            if not groups:
                continue
            aggregation = _business_aggregation(metric)
            charts.append({
                "type": "bar",
                "title": f"{'Total' if aggregation == 'sum' else 'Average'} {metric} by {dimension}",
                "aggregation": aggregation,
                "x_key": "category",
                "data": [
                    {"category": group["group"], "value": group[aggregation]}
                    for group in groups
                ],
            })

    for name in metric_columns[:2]:
        if len(charts) >= MAX_CHARTS:
            break
        values = pd.to_numeric(frame[name], errors="coerce").dropna()
        if len(values) < 2 or values.nunique() <= 1:
            continue
        counts, edges = np.histogram(values, bins=min(10, max(4, int(math.sqrt(len(values))))))
        charts.append({
            "type": "bar",
            "title": f"Distribution of {name}",
            "aggregation": "count",
            "x_key": "range",
            "data": [
                {"range": f"{_rounded(edges[index])} - {_rounded(edges[index + 1])}", "value": int(counts[index])}
                for index in range(len(counts))
            ],
        })

    for name in category_columns[:2]:
        if len(charts) >= MAX_CHARTS:
            break
        values = frame[name].dropna().astype(str).value_counts().head(8)
        if values.empty:
            continue
        charts.append({
            "type": "bar",
            "title": f"Records by {name}",
            "aggregation": "count",
            "x_key": "category",
            "data": [{"category": value[:60], "value": int(count)} for value, count in values.items()],
        })

    return [
        {
            **chart,
            "id": f"{chart['type']}:{chart['title']}:{chart['x_key']}",
            "source": "generated",
            "display_type": chart["type"],
            "methodology": calculation_methodology()["date_rollup" if chart["x_key"] == "period" else "grouped_summary"],
        }
        for chart in charts[:MAX_CHARTS]
    ]


def _grouped_evidence(
    frame: pd.DataFrame,
    numeric_columns: list[str],
    category_columns: list[str],
) -> list[dict[str, Any]]:
    evidence: list[dict[str, Any]] = []
    for metric in numeric_columns:
        for category in category_columns:
            grouped = frame.groupby(category, dropna=False, observed=True)[metric].agg(["sum", "mean", "count"])
            aggregation = _business_aggregation(metric)
            grouped = grouped[grouped["count"] > 0].sort_values(aggregation, ascending=False).head(MAX_GROUPS_PER_DIMENSION)
            values = [
                {
                    "group": "(missing)" if pd.isna(value) else str(value)[:80],
                    "sum": _rounded(row["sum"]),
                    "mean": _rounded(row["mean"]),
                    "aggregate_value": _rounded(row[aggregation]),
                    "count": int(row["count"]),
                }
                for value, row in grouped.iterrows()
            ]
            if values:
                evidence.append({
                    "dimension": category,
                    "metric": metric,
                    "aggregation": aggregation,
                    "top_groups": values,
                })
    return evidence


def _safe_record(record: Mapping[str, Any]) -> dict[str, Any]:
    return {str(key): _json_value(value) for key, value in record.items()}


def _json_value(value: Any) -> Any:
    if value is None or value is pd.NA:
        return None
    if isinstance(value, pd.Timestamp):
        return None if pd.isna(value) else value.isoformat()
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, (str, int, float, bool)):
        return value
    if pd.isna(value):
        return None
    return str(value)[:200]


def build_ai_evidence(analysis: Mapping[str, Any], objective: str) -> dict[str, Any]:
    profile = analysis["profile"]
    summaries = dict(list(analysis["numeric_summary"].items())[:12])
    grouped_evidence = [
        {
            "dimension": item["dimension"],
            "metric": item["metric"],
            "aggregation": item["aggregation"],
            "top_groups": item["top_groups"][:MAX_AI_GROUPS_PER_DIMENSION],
        }
        for item in analysis["grouped_evidence"][:MAX_AI_GROUPED_EVIDENCE]
    ]
    time_series = [
        {
            "date_column": item["date_column"],
            "metric": item["metric"],
            "aggregation": item["aggregation"],
            "frequency": item["frequency_label"],
            "points": item["points"][-MAX_AI_TIME_SERIES_POINTS:],
        }
        for item in analysis["time_series"][:MAX_TREND_METRICS]
    ]
    column_lookup = {column["name"]: column for column in profile["columns"]}
    relevant_column_names = list(dict.fromkeys([
        *summaries.keys(),
        *(item["date_column"] for item in time_series),
        *(item["dimension"] for item in grouped_evidence),
        *(column["name"] for column in profile["columns"][:20]),
    ]))
    available_columns = [
        {
            "name": name,
            "type": column_lookup[name]["type"],
            "role": column_lookup[name]["role"],
        }
        for name in relevant_column_names[:32]
        if name in column_lookup
    ]
    return {
        "business_objective": objective[:500],
        "dataset_shape": {
            "rows": analysis["row_count"],
            "columns": analysis["column_count"],
            "quality_score": profile["quality_score"],
            "duplicate_rows": profile["duplicate_rows"],
            "missing_cells": profile["missing_cells"],
            "outlier_cells": profile["outlier_cells"],
        },
        "numeric_summary": summaries,
        "categorical_summary": {
            name: values[:5] for name, values in list(analysis["categorical_summary"].items())[:5]
        },
        "time_series": time_series,
        "grouped_evidence": grouped_evidence,
        "available_columns": available_columns,
    }
