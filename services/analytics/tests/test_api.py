from fastapi.testclient import TestClient

import app.main as main
from app.main import RATE_LIMITS, SESSIONS, app
from app.gemini import InsightResponse


def test_public_upload_analysis_and_pdf_flow(monkeypatch) -> None:
    RATE_LIMITS.clear()
    SESSIONS.clear()
    pdf_tables: list[list[list[object]]] = []
    build_pdf_table = main._pdf_table

    def capture_pdf_table(rows, styles):
        pdf_tables.append(rows)
        return build_pdf_table(rows, styles)

    monkeypatch.setattr(main, "_pdf_table", capture_pdf_table)
    pdf_charts: list[dict[str, object]] = []
    build_pdf_chart = main._pdf_chart

    def capture_pdf_chart(chart_data):
        pdf_charts.append(chart_data)
        return build_pdf_chart(chart_data)

    monkeypatch.setattr(main, "_pdf_chart", capture_pdf_chart)
    client = TestClient(app)

    uploaded = client.post(
        "/api/upload",
        data={"objective": "Understand sales performance"},
        files={"file": ("sales.csv", b"period,region,revenue\n2025-01-01,West,10\n2025-02-01,East,30\n", "text/csv")},
    )

    assert uploaded.status_code == 200
    analysis_id = uploaded.json()["analysis_id"]
    assert uploaded.json()["profile"]["row_count"] == 2

    analyzed = client.post(
        f"/api/analyses/{analysis_id}/run",
        json={"selected_cleaning_action_ids": []},
    )
    assert analyzed.status_code == 200
    assert analyzed.json()["numeric_summary"]["revenue"]["mean"] == 20

    report = client.post(f"/api/analyses/{analysis_id}/report")
    assert report.status_code == 200
    assert report.headers["content-type"] == "application/pdf"
    assert "mirkorio-data-plus-report.pdf" in report.headers["content-disposition"]
    assert report.content.startswith(b"%PDF")
    table_headers = [table[0] for table in pdf_tables]
    assert ["Report detail", "Value"] in table_headers
    assert ["Period", "Value"] in table_headers
    assert ["Metric", "Primary value", "Formula", "Mean", "Median", "Min", "Max"] in table_headers
    assert any(["revenue", 40.0, "SUM(revenue)", 20.0, 20.0, 10.0, 30.0] == row for table in pdf_tables for row in table)
    assert ["Column", "Category", "Count"] in [table[0] for table in pdf_tables]
    assert ["Group by", "Metric", "Group", "Sum", "Mean", "Count"] in [table[0] for table in pdf_tables]
    assert any(["region", "West", 1] == row for table in pdf_tables for row in table)
    assert any(["region", "revenue", "West", 10.0, 10.0, 1] == row for table in pdf_tables for row in table)
    assert pdf_charts == analyzed.json()["charts"]
    assert {chart["type"] for chart in pdf_charts} == {"line", "bar"}


def test_uploaded_sheet_can_be_viewed_in_pages() -> None:
    RATE_LIMITS.clear()
    SESSIONS.clear()
    client = TestClient(app)
    uploaded = client.post(
        "/api/upload",
        data={"objective": "Understand sales performance"},
        files={"file": ("sales.csv", b"region,revenue\nWest,10\nWest,10\nEast,30\nNorth,20\n", "text/csv")},
    )
    analysis_id = uploaded.json()["analysis_id"]
    analyzed = client.post(
        f"/api/analyses/{analysis_id}/run",
        json={"selected_cleaning_action_ids": ["remove_duplicates"]},
    )

    first_page = client.get(f"/api/analyses/{analysis_id}/data?page=1&page_size=2")
    page = client.get(f"/api/analyses/{analysis_id}/data?page=2&page_size=2")
    too_large = client.get(f"/api/analyses/{analysis_id}/data?page_size=101")
    out_of_range = client.get(f"/api/analyses/{analysis_id}/data?page=3&page_size=2")

    assert page.status_code == 200
    assert analyzed.json()["row_count"] == 3
    assert first_page.json()["rows"] == [{"region": "West", "revenue": 10}, {"region": "West", "revenue": 10}]
    assert page.json() == {
        "columns": ["region", "revenue"],
        "rows": [{"region": "East", "revenue": 30}, {"region": "North", "revenue": 20}],
        "page": 2,
        "page_size": 2,
        "total_rows": 4,
        "total_pages": 2,
    }
    assert too_large.status_code == 422
    assert out_of_range.status_code == 422


def test_dashboard_filters_return_computed_results_without_mutating_full_analysis() -> None:
    RATE_LIMITS.clear()
    SESSIONS.clear()
    client = TestClient(app)
    uploaded = client.post(
        "/api/upload",
        data={"objective": "Understand sales performance"},
        files={
            "file": (
                "sales.csv",
                b"date,region,revenue\n2025-01-01,West,10\n2025-01-01,West,10\n2025-01-02,East,30\n2025-01-03,West,20\n",
                "text/csv",
            )
        },
    )
    analysis_id = uploaded.json()["analysis_id"]
    original = client.post(
        f"/api/analyses/{analysis_id}/run",
        json={"selected_cleaning_action_ids": ["remove_duplicates"]},
    )

    unfiltered = client.post(f"/api/analyses/{analysis_id}/dashboard", json={})
    filtered = client.post(
        f"/api/analyses/{analysis_id}/dashboard",
        json={
            "date_ranges": {"date": {"start": "2025-01-01", "end": "2025-01-03"}},
            "categories": {"region": ["West"]},
        },
    )
    no_rows = client.post(
        f"/api/analyses/{analysis_id}/dashboard",
        json={"date_ranges": {"date": {"start": "2026-01-01", "end": "2026-01-02"}}},
    )
    invalid = client.post(
        f"/api/analyses/{analysis_id}/dashboard",
        json={"categories": {"region": ["North"]}},
    )

    assert original.status_code == 200
    assert unfiltered.json()["row_count"] == 3
    assert unfiltered.json()["numeric_summary"]["revenue"]["sum"] == 60
    assert filtered.status_code == 200
    assert filtered.json()["row_count"] == 2
    assert filtered.json()["numeric_summary"]["revenue"]["sum"] == 30
    assert filtered.json()["filter_options"] == original.json()["filter_options"]
    assert no_rows.status_code == 200
    assert no_rows.json()["row_count"] == 0
    assert no_rows.json()["numeric_summary"] == {}
    assert invalid.status_code == 422
    assert SESSIONS[analysis_id].result["row_count"] == 3


def test_insights_and_chat_use_active_filter_evidence(monkeypatch) -> None:
    RATE_LIMITS.clear()
    SESSIONS.clear()
    captured_insight_evidence: list[dict[str, object]] = []
    captured_chat_evidence: list[dict[str, object]] = []

    async def fake_generate_insights(evidence):
        captured_insight_evidence.append(evidence)
        return InsightResponse(
            executive_summary="West insight",
            insights=["West has the lower revenue view."],
            opportunities=[],
            risks=[],
            recommendations=["Review West revenue."],
        )

    async def fake_answer_question(evidence, question, history):
        captured_chat_evidence.append(evidence)
        return "West revenue is 30."

    monkeypatch.setattr(main, "generate_insights", fake_generate_insights)
    monkeypatch.setattr(main, "answer_question", fake_answer_question)
    client = TestClient(app)
    uploaded = client.post(
        "/api/upload",
        data={"objective": "Understand regional sales"},
        files={
            "file": (
                "sales.csv",
                b"date,region,revenue\n2025-01-01,West,10\n2025-01-02,West,20\n2025-01-03,East,30\n",
                "text/csv",
            )
        },
    )
    analysis_id = uploaded.json()["analysis_id"]
    client.post(f"/api/analyses/{analysis_id}/run", json={"selected_cleaning_action_ids": []})
    filters = {"date_ranges": {}, "categories": {"region": ["West"]}}

    insights = client.post(f"/api/analyses/{analysis_id}/insights", json=filters)
    chat = client.post(
        f"/api/analyses/{analysis_id}/chat",
        json={"question": "What is West revenue?", "filters": filters},
    )
    no_rows = client.post(
        f"/api/analyses/{analysis_id}/insights",
        json={"date_ranges": {"date": {"start": "2026-01-01", "end": "2026-01-31"}}, "categories": {}},
    )

    assert insights.status_code == 200
    assert insights.json()["executive_summary"] == "West insight"
    assert chat.status_code == 200
    assert chat.json()["answer"] == "West revenue is 30."
    assert captured_insight_evidence[0]["dataset_shape"]["rows"] == 2
    assert captured_chat_evidence[0]["dataset_shape"]["rows"] == 2
    assert no_rows.status_code == 422


def test_upload_rejects_requests_over_100_mb() -> None:
    client = TestClient(app)

    response = client.post(
        "/api/upload",
        content=b"",
        headers={"Content-Length": str(main.MAX_UPLOAD_REQUEST_BYTES + 1)},
    )

    assert response.status_code == 413
    assert response.json()["detail"] == "Files must be 100 MB or smaller."


def test_insights_explicitly_require_gemini_configuration(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    RATE_LIMITS.clear()
    SESSIONS.clear()
    client = TestClient(app)
    uploaded = client.post(
        "/api/upload",
        data={"objective": "Understand sales performance"},
        files={"file": ("sales.csv", b"region,revenue\nWest,10\nEast,30\n", "text/csv")},
    )
    analysis_id = uploaded.json()["analysis_id"]
    client.post(f"/api/analyses/{analysis_id}/run", json={"selected_cleaning_action_ids": []})

    response = client.post(f"/api/analyses/{analysis_id}/insights")

    assert response.status_code == 503
    assert "GEMINI_API_KEY" in response.json()["detail"]


def test_user_can_delete_transient_analysis() -> None:
    RATE_LIMITS.clear()
    SESSIONS.clear()
    client = TestClient(app)
    uploaded = client.post(
        "/api/upload",
        data={"objective": "Understand sales performance"},
        files={"file": ("sales.csv", b"region,revenue\nWest,10\nEast,30\n", "text/csv")},
    )
    analysis_id = uploaded.json()["analysis_id"]

    deleted = client.delete(f"/api/analyses/{analysis_id}")
    analyzed = client.post(f"/api/analyses/{analysis_id}/run", json={"selected_cleaning_action_ids": []})

    assert deleted.status_code == 204
    assert analyzed.status_code == 404


def test_local_cors_accepts_next_dev_fallback_port() -> None:
    client = TestClient(app)

    response = client.options(
        "/api/upload",
        headers={
            "Origin": "http://localhost:3001",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:3001"


def test_pdf_profit_chart_displays_values_and_preserves_negative_axis() -> None:
    drawing = main._pdf_chart({
        "type": "bar",
        "title": "Profit by Region",
        "x_key": "category",
        "data": [
            {"category": "North", "value": -100},
            {"category": "South", "value": 50},
        ],
    })

    chart = drawing.contents[0]
    assert chart.valueAxis.valueMin < -100
    assert chart.valueAxis.valueMax > 50
    assert chart.barLabelFormat(-100) == "-100"


def test_report_recomputes_selected_generated_chart_under_filters(monkeypatch) -> None:
    RATE_LIMITS.clear()
    SESSIONS.clear()
    client = TestClient(app)
    uploaded = client.post(
        "/api/upload",
        data={"objective": "Compare revenue by region"},
        files={
            "file": (
                "sales.csv",
                b"date,region,revenue\n2025-01-01,West,10\n2025-02-01,East,30\n2025-03-01,West,20\n",
                "text/csv",
            )
        },
    )
    analysis_id = uploaded.json()["analysis_id"]
    analyzed = client.post(f"/api/analyses/{analysis_id}/run", json={"selected_cleaning_action_ids": []})
    category_chart = next(chart for chart in analyzed.json()["charts"] if chart["x_key"] == "category")

    captured_tables: list[list[list[object]]] = []
    build_pdf_table = main._pdf_table

    def capture_pdf_table(rows, styles):
        captured_tables.append(rows)
        return build_pdf_table(rows, styles)

    monkeypatch.setattr(main, "_pdf_table", capture_pdf_table)
    report = client.post(
        f"/api/analyses/{analysis_id}/report",
        json={
            "filters": {"categories": {"region": ["West"]}},
            "visuals": [{
                "source": "generated",
                "chart_id": category_chart["id"],
                "display_type": "bar",
            }],
        },
    )

    assert report.status_code == 200
    assert ["Category", "Value"] in [table[0] for table in captured_tables]
    assert any(["West", "30"] == row for table in captured_tables for row in table)


def test_report_reuses_only_insights_for_matching_normalized_filter_scope(monkeypatch) -> None:
    RATE_LIMITS.clear()
    SESSIONS.clear()
    generated_scopes = 0

    async def fake_generate_insights(evidence):
        nonlocal generated_scopes
        generated_scopes += 1
        return InsightResponse(
            executive_summary=f"Insight summary {generated_scopes}",
            insights=["Scoped observation"],
            opportunities=["Scoped opportunity"],
            risks=["Scoped risk"],
            recommendations=["Scoped recommendation"],
        )

    monkeypatch.setattr(main, "generate_insights", fake_generate_insights)
    client = TestClient(app)
    uploaded = client.post(
        "/api/upload",
        data={"objective": "Compare revenue by region"},
        files={
            "file": (
                "sales.csv",
                b"region,revenue\nWest,10\nEast,30\n",
                "text/csv",
            )
        },
    )
    analysis_id = uploaded.json()["analysis_id"]
    client.post(f"/api/analyses/{analysis_id}/run", json={"selected_cleaning_action_ids": []})
    insights = client.post(
        f"/api/analyses/{analysis_id}/insights",
        json={"categories": {"region": ["West", "East"]}},
    )
    assert insights.status_code == 200

    captured_paragraphs: list[str] = []
    build_pdf_paragraph = main._pdf_paragraph

    def capture_pdf_paragraph(text, style):
        captured_paragraphs.append(str(text))
        return build_pdf_paragraph(text, style)

    monkeypatch.setattr(main, "_pdf_paragraph", capture_pdf_paragraph)

    def report_text(filters: dict[str, object]) -> list[str]:
        captured_paragraphs.clear()
        response = client.post(
            f"/api/analyses/{analysis_id}/report",
            json={"filters": filters, "visuals": []},
        )
        assert response.status_code == 200
        assert response.content.startswith(b"%PDF")
        return list(captured_paragraphs)

    matching_report = report_text({"categories": {"region": ["East", "West"]}})
    assert "Insight summary 1" in matching_report
    assert any("Scoped observation" in text for text in matching_report)
    assert "Filtered view" in matching_report

    mismatched_report = report_text({"categories": {"region": ["West"]}})
    assert any("unavailable for this filter selection" in text for text in mismatched_report)
    assert "Unavailable for this filter selection" in mismatched_report
    assert "Insight summary 1" not in mismatched_report
    assert not any("Scoped observation" in text for text in mismatched_report)

    unfiltered_report_without_matching_insights = report_text({})
    assert any("unavailable for this filter selection" in text for text in unfiltered_report_without_matching_insights)
    assert not any("Scoped observation" in text for text in unfiltered_report_without_matching_insights)
    assert generated_scopes == 1

    full_insights = client.post(f"/api/analyses/{analysis_id}/insights", json={})
    assert full_insights.status_code == 200
    unfiltered_report = report_text({})
    assert "Insight summary 2" in unfiltered_report
    assert "Full analysis" in unfiltered_report
    assert any("Scoped observation" in text for text in unfiltered_report)
    assert generated_scopes == 2


def test_report_rejects_stale_generated_chart_selection() -> None:
    RATE_LIMITS.clear()
    SESSIONS.clear()
    client = TestClient(app)
    uploaded = client.post(
        "/api/upload",
        data={"objective": "Review sales"},
        files={"file": ("sales.csv", b"region,revenue\nWest,10\nEast,30\n", "text/csv")},
    )
    analysis_id = uploaded.json()["analysis_id"]
    client.post(f"/api/analyses/{analysis_id}/run", json={"selected_cleaning_action_ids": []})

    response = client.post(
        f"/api/analyses/{analysis_id}/report",
        json={"visuals": [{
            "source": "generated",
            "chart_id": "not-a-current-chart",
            "display_type": "bar",
        }]},
    )

    assert response.status_code == 422
    assert "no longer available" in response.json()["detail"]


def test_pdf_visual_types_render_with_readable_date_labels() -> None:
    from reportlab.graphics import renderPDF

    for display_type, x_key in (
        ("bar", "category"),
        ("line", "period"),
        ("area", "period"),
        ("pie", "category"),
        ("donut", "category"),
        ("table", "category"),
    ):
        chart = {
            "type": "line" if display_type in ("line", "area") else "bar",
            "display_type": display_type,
            "x_key": x_key,
            "aggregation": "sum",
            "data": [
                {x_key: "2025-01" if x_key == "period" else "North", "value": 20},
                {x_key: "2025-02" if x_key == "period" else "South", "value": 35},
            ],
        }

        assert renderPDF.drawToString(main._pdf_chart(chart))

    assert main._pdf_chart_label("2025-01") == "January 2025"
    assert main._pdf_chart_label("2025-01-03") == "January 3, 2025"
