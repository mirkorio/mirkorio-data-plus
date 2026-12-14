import json
from io import BytesIO

import pandas as pd
import pytest

from app.analytics import (
    MAX_DATA_PAGE_SIZE,
    MAX_FILTER_VALUES,
    MAX_UPLOAD_BYTES,
    DatasetError,
    apply_dashboard_filters,
    analyze_dataset,
    build_ai_evidence,
    apply_cleaning_actions,
    dashboard_filter_options,
    dataset_page,
    load_dataset,
    make_cleaning_actions,
    profile_dataset,
)


def sample_csv() -> bytes:
    return (
        b"date,region,revenue\n"
        b"2025-01-01,West,10\n"
        b"2025-01-01,West,10\n"
        b"2025-02-01,East,30\n"
        b"2025-03-01,West,\n"
    )


def test_profile_detects_data_quality_issues_and_column_roles() -> None:
    frame = load_dataset(sample_csv(), "sales.csv")

    profile = profile_dataset(frame)

    assert profile["row_count"] == 4
    assert profile["duplicate_rows"] == 1
    assert profile["missing_cells"] == 1
    assert profile["quality_score"] < 100
    assert {column["name"]: column["type"] for column in profile["columns"]} == {
        "date": "date",
        "region": "category",
        "revenue": "number",
    }


def test_cleaning_requires_explicit_selection_and_returns_applied_report() -> None:
    frame = load_dataset(sample_csv(), "sales.csv")
    actions, action_map = make_cleaning_actions(frame)

    assert {action["id"] for action in actions} == {"remove_duplicates", "fill_missing_2"}
    unchanged, no_changes = apply_cleaning_actions(frame, [], action_map)
    assert len(unchanged) == 4
    assert no_changes == []

    cleaned, applied = apply_cleaning_actions(frame, ["fill_missing_2", "remove_duplicates"], action_map)
    same_cleaned, _ = apply_cleaning_actions(frame, ["remove_duplicates", "fill_missing_2"], action_map)

    assert cleaned.equals(same_cleaned)
    assert len(cleaned) == 3
    assert cleaned["revenue"].isna().sum() == 0
    assert applied[0]["rows_removed"] == 1
    assert applied[1]["values_filled"] == 1


def test_analysis_builds_grounded_grouped_evidence_and_json_safe_charts() -> None:
    frame = load_dataset(sample_csv(), "sales.csv")
    actions, action_map = make_cleaning_actions(frame)
    cleaned, applied = apply_cleaning_actions(frame, list(action_map), action_map)
    result = analyze_dataset(cleaned, profile_dataset(cleaned), applied)

    by_region_revenue = next(
        item for item in result["grouped_evidence"]
        if item["dimension"] == "region" and item["metric"] == "revenue"
    )
    assert by_region_revenue["top_groups"][0]["group"] == "East"
    assert by_region_revenue["top_groups"][0]["sum"] == 30
    assert result["charts"]
    json.dumps(result)


def test_load_dataset_rejects_bad_formats_and_oversized_uploads() -> None:
    with pytest.raises(DatasetError, match="CSV or XLSX"):
        load_dataset(b"a,b\n1,2", "sales.txt")
    with pytest.raises(DatasetError, match="100 MB"):
        load_dataset(b"x" * (MAX_UPLOAD_BYTES + 1), "sales.csv")


def test_load_dataset_reads_xlsx() -> None:
    output = BytesIO()
    pd.DataFrame({"sales": [10, 20], "region": ["West", "East"]}).to_excel(output, index=False)

    frame = load_dataset(output.getvalue(), "sales.xlsx")

    assert frame.to_dict(orient="records") == [
        {"sales": 10, "region": "West"},
        {"sales": 20, "region": "East"},
    ]


def test_dashboard_filters_apply_date_and_category_together() -> None:
    frame = pd.DataFrame({
        "date": pd.to_datetime(["2025-01-01", "2025-01-02", "2025-01-03", "2025-01-04"]),
        "region": ["West", "East", "East", "West"],
        "revenue": [10, 20, 30, 40],
    })

    filtered = apply_dashboard_filters(
        frame,
        {"date": {"start": "2025-01-02", "end": "2025-01-03"}},
        {"region": ["East"]},
    )

    assert filtered["revenue"].tolist() == [20, 30]


def test_dashboard_filter_options_are_bounded_and_invalid_values_are_rejected() -> None:
    frame = pd.DataFrame({
        "date": pd.to_datetime(["2025-01-01", "2025-01-02"]),
        "region": ["West", "East"],
    })

    options = dashboard_filter_options(frame)
    assert options["dates"] == [{"column": "date", "minimum": "2025-01-01", "maximum": "2025-01-02"}]
    assert options["categories"] == [{"column": "region", "values": ["East", "West"]}]

    with pytest.raises(DatasetError, match="not available"):
        apply_dashboard_filters(frame, {}, {"missing": ["West"]})
    with pytest.raises(DatasetError, match="not available"):
        apply_dashboard_filters(frame, {}, {"region": ["North"]})
    with pytest.raises(DatasetError, match="start date"):
        apply_dashboard_filters(frame, {"date": {"start": "2025-01-03", "end": "2025-01-02"}}, {})

    too_many_values = [f"Region {index}" for index in range(MAX_FILTER_VALUES + 1)]
    with pytest.raises(DatasetError, match="Choose no more than"):
        apply_dashboard_filters(frame, {}, {"region": too_many_values})


def test_dashboard_filter_options_omit_high_cardinality_categories() -> None:
    frame = pd.DataFrame({"region": [f"Region {index % 101}" for index in range(2_020)]})

    options = dashboard_filter_options(frame)

    assert options["categories"] == []


def test_dashboard_filters_can_return_no_matching_rows() -> None:
    frame = pd.DataFrame({
        "date": pd.to_datetime(["2025-01-01", "2025-01-02"]),
        "region": ["West", "East"],
        "revenue": [10, 20],
    })

    no_rows = apply_dashboard_filters(frame, {"date": {"start": "2026-01-01", "end": None}}, {})

    assert no_rows.empty
    assert list(no_rows.columns) == list(frame.columns)


def test_dataset_page_returns_bounded_rows_and_metadata() -> None:
    frame = pd.DataFrame({"region": ["West", "East", "North"], "sales": [10, 20, 30]})

    first_page = dataset_page(frame, 1, 2)
    second_page = dataset_page(frame, 2, 2)

    assert first_page == {
        "columns": ["region", "sales"],
        "rows": [{"region": "West", "sales": 10}, {"region": "East", "sales": 20}],
        "page": 1,
        "page_size": 2,
        "total_rows": 3,
        "total_pages": 2,
    }
    assert second_page["rows"] == [{"region": "North", "sales": 30}]
    with pytest.raises(DatasetError, match="available data"):
        dataset_page(frame, 3, 2)
    with pytest.raises(DatasetError, match=f"between 1 and {MAX_DATA_PAGE_SIZE}"):
        dataset_page(frame, 1, MAX_DATA_PAGE_SIZE + 1)


def test_profile_counts_potential_numeric_outliers() -> None:
    frame = pd.DataFrame({"sales": [10, 10, 10, 100]})

    profile = profile_dataset(frame)

    assert profile["outlier_cells"] == 1
    assert profile["columns"][0]["outliers"] == 1


def test_sales_analysis_uses_business_metrics_dates_and_all_segments() -> None:
    dates = [
        "2026-01-03", "2026-01-12", "2026-01-29", "2026-02-04", "2026-02-24",
        "2026-03-05", "2026-03-30", "2026-07-12", "2026-09-11", "2026-11-25",
    ]
    frame = pd.DataFrame({
        "index": range(10),
        "Order_ID": [f"ORD-{1000 + index}" for index in range(10)],
        "Order_Date": dates,
        "Region": ["NCR"] * 5 + ["Region V"] * 5,
        "Customer_Segment": ["Retail"] * 9 + ["Corporate"],
        "Product": ["Laptop A", "Printer"] * 5,
        "Quantity": list(range(1, 11)),
        "Unit_Price": [10] * 9 + [50],
        "Revenue": [100 * value for value in range(1, 11)],
        "Marketing_Spend": [10 * value for value in range(1, 11)],
        "Profit": [10 * value for value in range(1, 11)],
    })
    workbook = BytesIO()
    frame.to_excel(workbook, index=False)
    frame = load_dataset(workbook.getvalue(), "sales.xlsx")
    objective = "Understand sales and profit trends by product, region, and customer segment"

    profile = profile_dataset(frame)
    result = analyze_dataset(frame, profile, [], objective)
    ai_evidence = build_ai_evidence(result, objective)

    roles = {column["name"]: column["role"] for column in profile["columns"]}
    assert roles["index"] == "identifier"
    assert roles["Order_ID"] == "identifier"
    assert roles["Order_Date"] == "dimension"
    assert result["numeric_summary"]["Profit"]["sum"] == 550
    assert result["numeric_summary"]["Profit"]["count"] == 10
    assert result["numeric_summary"]["Revenue"]["sum"] == 5500

    profit_trend = next(item for item in result["time_series"] if item["metric"] == "Profit")
    assert profit_trend["date_column"] == "Order_Date"
    assert profit_trend["frequency_label"] == "Month"
    assert {point["period"]: point["sum"] for point in profit_trend["points"]}["2026-01"] == 60
    unit_price_trend = next(item for item in result["time_series"] if item["metric"] == "Unit_Price")
    assert unit_price_trend["aggregation"] == "mean"
    assert result["numeric_summary"]["Unit_Price"]["aggregate_value"] == 14
    assert any(chart["title"] == "Average Unit_Price by Month" for chart in result["charts"])
    price_by_segment = next(
        item for item in result["grouped_evidence"]
        if item["dimension"] == "Customer_Segment" and item["metric"] == "Unit_Price"
    )
    assert price_by_segment["top_groups"][0]["group"] == "Corporate"
    assert price_by_segment["top_groups"][0]["aggregate_value"] == 50

    profit_by_region = next(
        item for item in result["grouped_evidence"]
        if item["dimension"] == "Region" and item["metric"] == "Profit"
    )
    assert profit_by_region["top_groups"][0] == {
        "group": "Region V", "sum": 400.0, "mean": 80.0, "aggregate_value": 400.0, "count": 5,
    }
    assert profit_by_region["aggregation"] == "sum"
    assert {item["dimension"] for item in result["grouped_evidence"] if item["metric"] == "Profit"} == {
        "Region", "Customer_Segment", "Product",
    }
    assert any(chart["title"] == "Total Profit by Month" for chart in result["charts"])
    assert any(chart["title"] == "Total Revenue by Product" for chart in result["charts"])

    encoded_evidence = json.dumps(ai_evidence)
    assert ai_evidence["numeric_summary"]["Profit"]["aggregate_value"] == 550
    assert any(item["metric"] == "Profit" for item in ai_evidence["time_series"])
    assert {item["dimension"] for item in ai_evidence["grouped_evidence"] if item["metric"] == "Profit"} == {
        "Region", "Customer_Segment", "Product",
    }
    assert "ORD-1000" not in encoded_evidence
    assert len(encoded_evidence) < 24_000


def test_ai_evidence_stays_bounded_for_wide_datasets() -> None:
    row_count = 100
    data = {
        "Order_Date": [f"2026-{(index // 28) + 1:02d}-{(index % 28) + 1:02d}" for index in range(row_count)],
    }
    for index in range(15):
        data[f"Metric_{index:02d}"] = list(range(index, index + row_count))
    for index in range(84):
        data[f"Dimension_{index:02d}"] = [f"Group {row % 5} " + ("x" * 60) for row in range(row_count)]
    objective = "Analyze this workbook " + ("x" * 480)

    frame = pd.DataFrame(data)
    result = analyze_dataset(frame, profile_dataset(frame), [], objective)
    encoded_evidence = json.dumps(build_ai_evidence(result, objective), ensure_ascii=True, separators=(",", ":"))

    assert len(result["grouped_evidence"]) == 40
    assert len(json.loads(encoded_evidence)["grouped_evidence"]) == 14
    assert len(encoded_evidence) < 24_000
