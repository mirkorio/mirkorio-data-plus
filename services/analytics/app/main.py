from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date
from io import BytesIO
import os
import secrets
import time
import threading
from typing import Any, Literal

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse, Response
from pydantic import BaseModel, Field
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.charts.lineplots import LinePlot
from reportlab.graphics.charts.piecharts import Pie
from reportlab.graphics.shapes import Drawing, Polygon, String
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .analytics import (
    MAX_DATA_PAGE_SIZE,
    MAX_FILTER_COLUMNS,
    MAX_UPLOAD_BYTES,
    DatasetError,
    apply_dashboard_filters,
    analyze_dataset,
    apply_cleaning_actions,
    build_ai_evidence,
    dataset_page,
    load_dataset,
    make_cleaning_actions,
    preview_rows,
    profile_dataset,
)
from .gemini import GeminiServiceError, answer_question, generate_insights

SESSION_TTL_SECONDS = 60 * 60
MAX_ACTIVE_SESSIONS = 10
MAX_REPORT_VISUALS = 20
MAX_UPLOAD_REQUEST_BYTES = MAX_UPLOAD_BYTES + 256 * 1024
RATE_LIMITS: dict[tuple[str, str], list[float]] = {}
RATE_LIMIT_LOCK = threading.Lock()
SESSIONS: dict[str, "AnalysisSession"] = {}


@dataclass
class AnalysisSession:
    raw_frame: Any
    objective: str
    profile: dict[str, Any]
    cleaning_actions: list[dict[str, Any]]
    action_map: dict[str, dict[str, Any]]
    expires_at: float
    selected_cleaning_action_ids: list[str] = field(default_factory=list)
    result: dict[str, Any] | None = None
    insights: dict[str, Any] | None = None
    insights_scope: dict[str, Any] | None = None
    chat_history: list[dict[str, str]] = field(default_factory=list)


class RunAnalysisRequest(BaseModel):
    selected_cleaning_action_ids: list[str] = Field(default_factory=list, max_length=100)


class DateRangeFilter(BaseModel):
    start: date | None = None
    end: date | None = None


class DashboardFilterRequest(BaseModel):
    date_ranges: dict[str, DateRangeFilter] = Field(default_factory=dict, max_length=MAX_FILTER_COLUMNS)
    categories: dict[str, list[str]] = Field(default_factory=dict, max_length=MAX_FILTER_COLUMNS)


class ReportVisualSelection(BaseModel):
    source: Literal["generated"]
    chart_id: str = Field(min_length=1, max_length=500)
    display_type: Literal["bar", "line", "area", "pie", "donut", "table"]


class ReportSnapshotRequest(BaseModel):
    filters: DashboardFilterRequest = Field(default_factory=DashboardFilterRequest)
    visuals: list[ReportVisualSelection] = Field(default_factory=list, max_length=MAX_REPORT_VISUALS)


class ChatRequest(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    filters: DashboardFilterRequest = Field(default_factory=DashboardFilterRequest)


async def _cleanup_expired_sessions() -> None:
    while True:
        await asyncio.sleep(300)
        now = time.monotonic()
        expired = [session_id for session_id, session in SESSIONS.items() if session.expires_at <= now]
        for session_id in expired:
            SESSIONS.pop(session_id, None)


@asynccontextmanager
async def lifespan(_: FastAPI):
    cleanup_task = asyncio.create_task(_cleanup_expired_sessions())
    try:
        yield
    finally:
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="Mirkorio Data + API", version="0.1.0", lifespan=lifespan)
allowed_origins = [
    origin.strip()
    for origin in os.getenv("ANALYTICS_ALLOWED_ORIGINS", "http://localhost:3000").split(",")
    if origin.strip()
]
local_origin_pattern = r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$" if os.getenv("DATAPILOT_ENV", "development") == "development" else None
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_origin_regex=local_origin_pattern,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type"],
)


def _limit_request(request: Request, bucket: str, limit: int, window: int) -> None:
    now = time.monotonic()
    client_ip = request.client.host if request.client else "unknown"
    key = (bucket, client_ip)
    with RATE_LIMIT_LOCK:
        recent = [timestamp for timestamp in RATE_LIMITS.get(key, []) if timestamp > now - window]
        if len(recent) >= limit:
            raise HTTPException(status_code=429, detail="Too many requests. Wait a bit and try again.")
        recent.append(now)
        RATE_LIMITS[key] = recent
        if len(RATE_LIMITS) > 10_000:
            stale_before = now - 3600
            for stale_key in [
                rate_key for rate_key, values in RATE_LIMITS.items()
                if not values or values[-1] <= stale_before
            ]:
                RATE_LIMITS.pop(stale_key, None)


def _get_session(analysis_id: str) -> AnalysisSession:
    session = SESSIONS.get(analysis_id)
    if session is None or session.expires_at <= time.monotonic():
        SESSIONS.pop(analysis_id, None)
        raise HTTPException(status_code=404, detail="This analysis has expired. Upload the dataset again to continue.")
    session.expires_at = time.monotonic() + SESSION_TTL_SECONDS
    return session


def _ensure_analysis(session: AnalysisSession) -> dict[str, Any]:
    if session.result is None:
        raise HTTPException(status_code=409, detail="Review the cleaning options and run the analysis first.")
    return session.result


def _filtered_session_frame(
    session: AnalysisSession,
    filters: DashboardFilterRequest,
) -> tuple[Any, Any, list[dict[str, Any]]]:
    try:
        cleaned, applied = apply_cleaning_actions(
            session.raw_frame,
            session.selected_cleaning_action_ids,
            session.action_map,
        )
        filtered = apply_dashboard_filters(
            cleaned,
            {
                column: {
                    "start": bounds.start.isoformat() if bounds.start else None,
                    "end": bounds.end.isoformat() if bounds.end else None,
                }
                for column, bounds in filters.date_ranges.items()
            },
            filters.categories,
            session.result["filter_options"] if session.result else None,
        )
    except DatasetError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return cleaned, filtered, applied


def _normalized_filter_scope(filters: DashboardFilterRequest) -> dict[str, Any]:
    date_ranges = {
        column: {
            "start": bounds.start.isoformat() if bounds.start else None,
            "end": bounds.end.isoformat() if bounds.end else None,
        }
        for column, bounds in sorted(filters.date_ranges.items())
        if bounds.start is not None or bounds.end is not None
    }
    categories = {
        column: sorted(set(values))
        for column, values in sorted(filters.categories.items())
        if values
    }
    return {"date_ranges": date_ranges, "categories": categories}


@app.middleware("http")
async def reject_oversized_upload(request: Request, call_next: Any) -> Any:
    if request.url.path == "/api/upload" and request.method == "POST":
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                declared_length = int(content_length)
            except ValueError:
                return JSONResponse(status_code=400, content={"detail": "Invalid Content-Length header."})
            if declared_length > MAX_UPLOAD_REQUEST_BYTES:
                return JSONResponse(status_code=413, content={"detail": "Files must be 100 MB or smaller."})
    return await call_next(request)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/upload")
def upload_dataset(
    request: Request,
    file: UploadFile = File(...),
    objective: str = Form(..., min_length=3, max_length=500),
) -> dict[str, Any]:
    _limit_request(request, "upload", limit=10, window=60)
    cleaned_objective = objective.strip()
    if len(cleaned_objective) < 3:
        file.file.close()
        raise HTTPException(status_code=422, detail="Enter a business objective with at least 3 characters.")
    content = file.file.read(MAX_UPLOAD_BYTES + 1)
    try:
        frame = load_dataset(content, file.filename or "")
    except DatasetError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    finally:
        file.file.close()

    now = time.monotonic()
    expired = [session_id for session_id, session in SESSIONS.items() if session.expires_at <= now]
    for session_id in expired:
        SESSIONS.pop(session_id, None)
    if len(SESSIONS) >= MAX_ACTIVE_SESSIONS:
        raise HTTPException(status_code=503, detail="The analytics service is busy. Try again shortly.")

    profile = profile_dataset(frame)
    cleaning_actions, action_map = make_cleaning_actions(frame)
    analysis_id = secrets.token_urlsafe(24)
    SESSIONS[analysis_id] = AnalysisSession(
        raw_frame=frame,
        objective=cleaned_objective,
        profile=profile,
        cleaning_actions=cleaning_actions,
        action_map=action_map,
        expires_at=now + SESSION_TTL_SECONDS,
    )
    return {
        "analysis_id": analysis_id,
        "filename": file.filename or "dataset",
        "profile": profile,
        "cleaning_actions": cleaning_actions,
        "preview": {"columns": [str(column) for column in frame.columns], "rows": preview_rows(frame)},
        "expires_in_minutes": SESSION_TTL_SECONDS // 60,
    }


@app.delete("/api/analyses/{analysis_id}", status_code=204)
def delete_analysis(analysis_id: str, request: Request) -> Response:
    _limit_request(request, "delete", limit=60, window=60)
    SESSIONS.pop(analysis_id, None)
    return Response(status_code=204)


@app.get("/api/analyses/{analysis_id}/data")
def get_dataset_page(
    analysis_id: str,
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=MAX_DATA_PAGE_SIZE),
) -> dict[str, Any]:
    _limit_request(request, "dataset-page", limit=120, window=60)
    session = _get_session(analysis_id)
    try:
        return dataset_page(session.raw_frame, page, page_size)
    except DatasetError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.post("/api/analyses/{analysis_id}/run")
def run_analysis(
    analysis_id: str,
    payload: RunAnalysisRequest,
    request: Request,
) -> dict[str, Any]:
    _limit_request(request, "analyze", limit=20, window=60)
    session = _get_session(analysis_id)
    try:
        cleaned, applied = apply_cleaning_actions(
            session.raw_frame,
            payload.selected_cleaning_action_ids,
            session.action_map,
        )
    except DatasetError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    cleaned_profile = profile_dataset(cleaned)
    session.result = analyze_dataset(cleaned, cleaned_profile, applied, session.objective)
    session.selected_cleaning_action_ids = list(payload.selected_cleaning_action_ids)
    session.insights = None
    session.insights_scope = None
    session.chat_history.clear()
    return session.result


@app.post("/api/analyses/{analysis_id}/dashboard")
def update_dashboard(
    analysis_id: str,
    payload: DashboardFilterRequest,
    request: Request,
) -> dict[str, Any]:
    _limit_request(request, "dashboard", limit=20, window=60)
    session = _get_session(analysis_id)
    _ensure_analysis(session)
    _, filtered, applied = _filtered_session_frame(session, payload)

    return analyze_dataset(
        filtered,
        profile_dataset(filtered),
        applied,
        session.objective,
        session.result["filter_options"],
    )


@app.post("/api/analyses/{analysis_id}/insights")
async def create_insights(
    analysis_id: str,
    request: Request,
    payload: DashboardFilterRequest = DashboardFilterRequest(),
) -> dict[str, Any]:
    _limit_request(request, "gemini", limit=20, window=3600)
    session = _get_session(analysis_id)
    _ensure_analysis(session)
    _, filtered, applied = _filtered_session_frame(session, payload)
    if len(filtered) == 0:
        raise HTTPException(status_code=422, detail="No rows match the active filters, so insights cannot be generated.")
    result = analyze_dataset(
        filtered,
        profile_dataset(filtered),
        applied,
        session.objective,
        session.result["filter_options"],
    )
    try:
        insights = await generate_insights(build_ai_evidence(result, session.objective))
    except GeminiServiceError as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from error
    session.insights = insights.model_dump()
    session.insights_scope = _normalized_filter_scope(payload)
    return session.insights


@app.post("/api/analyses/{analysis_id}/chat")
async def chat(analysis_id: str, payload: ChatRequest, request: Request) -> dict[str, str]:
    _limit_request(request, "gemini", limit=20, window=3600)
    session = _get_session(analysis_id)
    _ensure_analysis(session)
    question = payload.question.strip()
    if len(question) < 2:
        raise HTTPException(status_code=422, detail="Ask a question with at least 2 non-space characters.")
    _, filtered, applied = _filtered_session_frame(session, payload.filters)
    if len(filtered) == 0:
        raise HTTPException(status_code=422, detail="No rows match the active filters, so a follow-up answer cannot be generated.")
    result = analyze_dataset(
        filtered,
        profile_dataset(filtered),
        applied,
        session.objective,
        session.result["filter_options"],
    )
    try:
        answer = await answer_question(
            build_ai_evidence(result, session.objective),
            question,
            session.chat_history,
        )
    except GeminiServiceError as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from error
    session.chat_history.extend([
        {"role": "user", "content": question[:500]},
        {"role": "assistant", "content": answer[:1200]},
    ])
    session.chat_history = session.chat_history[-8:]
    return {"answer": answer}


def _pdf_paragraph(text: Any, style: Any) -> Paragraph:
    from xml.sax.saxutils import escape

    return Paragraph(escape(str(text)), style)


def _pdf_table(rows: list[list[Any]], styles: Any) -> Table:
    wrapped_rows = [
        [
            _pdf_paragraph(cell, styles["Heading4"] if row_index == 0 else styles["BodyText"])
            for cell in row
        ]
        for row_index, row in enumerate(rows)
    ]
    column_count = max((len(row) for row in rows), default=1)
    column_width = 7.2 * inch / max(column_count, 1)
    table = Table(
        wrapped_rows,
        colWidths=[column_width] * column_count,
        repeatRows=1,
        hAlign="LEFT",
    )
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8f0ed")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#17352f")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d5ded9")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("PADDING", (0, 0), (-1, -1), 6),
    ]))
    return table


def _pdf_footer(canvas: Any, document: Any) -> None:
    canvas.saveState()
    page_width, _ = letter
    canvas.setFillColor(colors.HexColor("#28664f"))
    canvas.rect(0, letter[1] - 0.12 * inch, page_width, 0.12 * inch, fill=1, stroke=0)
    canvas.setStrokeColor(colors.HexColor("#d5ded9"))
    canvas.line(0.65 * inch, 0.52 * inch, page_width - 0.65 * inch, 0.52 * inch)
    canvas.setFillColor(colors.HexColor("#51645d"))
    canvas.setFont("Helvetica", 8)
    canvas.drawString(0.65 * inch, 0.34 * inch, "Mirkorio Data +")
    canvas.drawRightString(page_width - 0.65 * inch, 0.34 * inch, f"Page {document.page}")
    canvas.restoreState()


def _pdf_chart_label(value: Any) -> str:
    label = str(value)
    try:
        parsed_date = date.fromisoformat(label)
        label = (
            f"{parsed_date.strftime('%B')} {parsed_date.day}, {parsed_date.year}"
            if len(label) > 7
            else parsed_date.strftime("%B %Y")
        )
    except ValueError:
        try:
            parsed_month = time.strptime(label, "%Y-%m")
            label = time.strftime("%B %Y", parsed_month)
        except ValueError:
            pass
    return "".join(character if character.isprintable() else " " for character in label)[:60]


def _pdf_chart(chart_data: dict[str, Any]) -> Drawing:
    drawing = Drawing(500, 260)
    data = chart_data["data"]
    labels = [_pdf_chart_label(point[chart_data["x_key"]]) for point in data]
    values = [float(point["value"]) for point in data]
    display_type = chart_data.get("display_type", chart_data["type"])
    accent = colors.HexColor("#28664f")
    light_accent = colors.HexColor("#b5d5c5")

    if not values:
        drawing.add(String(250, 130, "No values available for this visualization.", textAnchor="middle", fontSize=9))
        return drawing

    if display_type in ("pie", "donut"):
        chart = Pie()
        chart.x = 155
        chart.y = 42
        chart.width = 185
        chart.height = 185
        chart.data = values
        chart.labels = labels
        chart.simpleLabels = 0
        chart.sideLabels = 1
        chart.innerRadiusFraction = 0.52 if display_type == "donut" else 0
        palette = [
            colors.HexColor("#28664f"),
            colors.HexColor("#61917a"),
            colors.HexColor("#a8c9b8"),
            colors.HexColor("#d8a456"),
            colors.HexColor("#52758c"),
            colors.HexColor("#bd755a"),
        ]
        for index, value in enumerate(values):
            chart.slices[index].fillColor = palette[index % len(palette)]
            chart.slices[index].strokeColor = colors.white
            chart.slices[index].strokeWidth = 0.5
        drawing.add(chart)
        return drawing

    if display_type in ("line", "area"):
        chart = LinePlot()
        chart.data = [tuple((index, value) for index, value in enumerate(values))]
        chart.x = 55
        chart.y = 55
        chart.width = 425
        chart.height = 165
        chart.joinedLines = 1
        chart.lines[0].strokeColor = accent
        chart.lines[0].strokeWidth = 2
        chart.lines[0].symbol = "Circle"
        chart.xValueAxis.valueMin = 0
        chart.xValueAxis.valueMax = max(1, len(labels) - 1)
        tick_indexes = (
            list(range(len(labels)))
            if len(labels) <= 6
            else sorted({round(index * (len(labels) - 1) / 5) for index in range(6)})
        )
        chart.xValueAxis.valueSteps = tick_indexes

        def period_label(value: float) -> str:
            index = int(round(value))
            return labels[index] if 0 <= index < len(labels) else ""

        chart.xValueAxis.labelTextFormat = period_label
        chart.xValueAxis.labels.fontSize = 7
        axis_min = min(0.0, min(values))
        axis_max = max(0.0, max(values))
        value_range = max(axis_max - axis_min, 1)
        chart.yValueAxis.valueMin = axis_min - (value_range * 0.12 if axis_min < 0 else 0)
        chart.yValueAxis.valueMax = axis_max + (value_range * 0.15 if axis_max > 0 else 0)
        chart.yValueAxis.labels.fontSize = 7
        chart.yValueAxis.visibleGrid = 1
        chart.yValueAxis.gridStrokeColor = colors.HexColor("#d5ded9")

        if display_type == "area":
            baseline = chart.y + chart.height * (0 - chart.yValueAxis.valueMin) / (
                chart.yValueAxis.valueMax - chart.yValueAxis.valueMin
            )
            plot_top = chart.y + chart.height
            plot_span = chart.yValueAxis.valueMax - chart.yValueAxis.valueMin
            polygon_points: list[float] = [chart.x, baseline]
            for index, value in enumerate(values):
                x = chart.x + (chart.width * index / max(len(values) - 1, 1))
                y = baseline + chart.height * (value - chart.yValueAxis.valueMin) / plot_span
                polygon_points.extend([x, min(y, plot_top)])
            polygon_points.extend([chart.x + chart.width, baseline])
            drawing.add(Polygon(polygon_points, fillColor=light_accent, strokeColor=None, strokeWidth=0))

        drawing.add(chart)
        if len(values) <= 12:
            plot_span = chart.yValueAxis.valueMax - chart.yValueAxis.valueMin
            for index, value in enumerate(values):
                x = chart.x + chart.width * index / max(len(values) - 1, 1)
                y = chart.y + chart.height * (value - chart.yValueAxis.valueMin) / plot_span
                drawing.add(String(
                    x,
                    min(y + 7, chart.y + chart.height - 2),
                    f"{value:,.2f}".rstrip("0").rstrip("."),
                    textAnchor="middle",
                    fontSize=6,
                    fillColor=colors.HexColor("#17352f"),
                ))
        axis_label = {"sum": "Sum", "mean": "Mean", "count": "Count"}.get(chart_data.get("aggregation", "sum"), "Value")
        drawing.add(String(270, 10, "Period", textAnchor="middle", fontSize=8))
        drawing.add(String(12, 150, axis_label, textAnchor="middle", angle=90, fontSize=8))
        return drawing

    if display_type == "table":
        drawing.add(String(250, 130, "Values are listed in the accompanying table.", textAnchor="middle", fontSize=9))
        return drawing

    if display_type != "bar":
        raise ValueError(f"Unsupported PDF chart type: {chart_data['type']}")

    chart = VerticalBarChart()
    chart.data = [tuple(values)]
    chart.x = 55
    chart.y = 85
    chart.width = 425
    chart.height = 145
    chart.categoryAxis.categoryNames = labels
    chart.categoryAxis.labels.angle = 40
    chart.categoryAxis.labels.boxAnchor = "ne"
    chart.categoryAxis.labels.fontSize = 6
    axis_min = min(0.0, min(values))
    axis_max = max(0.0, max(values))
    value_range = max(axis_max - axis_min, 1)
    chart.valueAxis.valueMin = axis_min - (value_range * 0.12 if axis_min < 0 else 0)
    chart.valueAxis.valueMax = axis_max + (value_range * 0.15 if axis_max > 0 else 0)
    chart.valueAxis.labels.fontSize = 7
    chart.valueAxis.visibleGrid = 1
    chart.valueAxis.gridStrokeColor = colors.HexColor("#d5ded9")
    chart.bars[0].fillColor = light_accent
    chart.bars[0].strokeColor = accent
    chart.barLabels.fontName = "Helvetica"
    chart.barLabels.fontSize = 7
    chart.barLabels.fillColor = colors.HexColor("#17352f")
    chart.barLabels.nudge = 4
    chart.barLabelFormat = lambda value: f"{value:,.2f}".rstrip("0").rstrip(".")
    drawing.add(chart)
    x_axis_label = "Period" if chart_data["x_key"] == "period" else ("Category" if chart_data["x_key"] == "category" else "Value range")
    y_axis_label = {"sum": "Sum", "mean": "Mean", "count": "Count"}.get(
        chart_data.get("aggregation", "count" if chart_data["x_key"] == "range" else "sum"),
        "Frequency" if chart_data["x_key"] == "range" else "Value",
    )
    drawing.add(String(270, 10, x_axis_label, textAnchor="middle", fontSize=8))
    drawing.add(String(12, 150, y_axis_label, textAnchor="middle", angle=90, fontSize=8))
    return drawing


def _report_visuals(
    current_result: dict[str, Any],
    selections: list[ReportVisualSelection],
) -> list[dict[str, Any]]:
    if not selections:
        return []

    generated_by_id = {chart["id"]: chart for chart in current_result["charts"]}
    selected_ids: set[str] = set()
    visuals: list[dict[str, Any]] = []
    for selection in selections:
        if selection.chart_id in selected_ids:
            raise HTTPException(status_code=422, detail="A report visualization can only be selected once.")
        chart = generated_by_id.get(selection.chart_id)
        if chart is None:
            raise HTTPException(status_code=422, detail="A selected chart is no longer available with these filters.")
        if selection.display_type in ("line", "area") and chart["x_key"] != "period":
            raise HTTPException(status_code=422, detail="Line and area report visuals require a date-based chart.")
        if selection.display_type in ("pie", "donut"):
            values = [float(point["value"]) for point in chart["data"]]
            if chart["x_key"] != "category" or any(value < 0 for value in values) or not any(values):
                raise HTTPException(status_code=422, detail="Pie and donut report visuals require non-negative category values.")
        selected_ids.add(selection.chart_id)
        visuals.append({**chart, "display_type": selection.display_type})
    return visuals


def _report_value_rows(chart_data: dict[str, Any]) -> list[list[Any]]:
    rows: list[list[Any]] = [[
        "Period" if chart_data["x_key"] == "period" else ("Category" if chart_data["x_key"] == "category" else "Group"),
        "Value",
    ]]
    rows.extend([
        [_pdf_chart_label(point[chart_data["x_key"]]), f"{float(point['value']):,.2f}".rstrip("0").rstrip(".")]
        for point in chart_data["data"]
    ])
    return rows


@app.post("/api/analyses/{analysis_id}/report")
def download_report(
    analysis_id: str,
    request: Request,
    payload: ReportSnapshotRequest | None = None,
) -> StreamingResponse:
    _limit_request(request, "report", limit=10, window=60)
    session = _get_session(analysis_id)
    initial_result = _ensure_analysis(session)
    filters = payload.filters if payload else DashboardFilterRequest()
    _, frame, applied_actions = _filtered_session_frame(session, filters)
    filter_scope = _normalized_filter_scope(filters)
    has_active_filters = bool(filter_scope["date_ranges"] or filter_scope["categories"])
    matching_insights = (
        session.insights
        if session.insights is not None and session.insights_scope == filter_scope
        else None
    )
    profile = profile_dataset(frame)
    result = analyze_dataset(
        frame,
        profile,
        applied_actions,
        session.objective,
        initial_result.get("filter_options"),
    )
    selections = payload.visuals if payload else [
        ReportVisualSelection(
            source="generated",
            chart_id=chart["id"],
            display_type=chart.get("display_type", chart["type"]),
        )
        for chart in result["charts"]
    ]
    visuals = _report_visuals(result, selections)
    profile = result["profile"]
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        rightMargin=0.65 * inch,
        leftMargin=0.65 * inch,
        topMargin=0.72 * inch,
        bottomMargin=0.72 * inch,
    )
    styles = getSampleStyleSheet()
    styles["Title"].fontName = "Helvetica-Bold"
    styles["Title"].fontSize = 23
    styles["Title"].leading = 27
    styles["Title"].textColor = colors.HexColor("#17352f")
    styles["Heading2"].fontName = "Helvetica-Bold"
    styles["Heading2"].textColor = colors.HexColor("#28664f")
    styles["Heading3"].fontName = "Helvetica-Bold"
    styles["Heading3"].textColor = colors.HexColor("#17352f")
    styles["BodyText"].fontName = "Helvetica"
    styles["BodyText"].leading = 13
    styles["BodyText"].textColor = colors.HexColor("#344740")
    active_filter_rows = [["Active filter", "Selection"]]
    for column, bounds in filter_scope["date_ranges"].items():
        active_filter_rows.append([
            column,
            f"{_pdf_chart_label(bounds['start']) if bounds['start'] else 'Any'} to "
            f"{_pdf_chart_label(bounds['end']) if bounds['end'] else 'Any'}",
        ])
    for column, values in filter_scope["categories"].items():
        active_filter_rows.append([column, ", ".join(values)])
    if matching_insights:
        insight_scope_label = "Filtered view" if has_active_filters else "Full analysis"
    elif session.insights:
        insight_scope_label = "Unavailable for this filter selection"
    else:
        insight_scope_label = "Not generated"
    story = [
        _pdf_paragraph("Analytics Report", styles["Title"]),
        _pdf_paragraph("Mirkorio Data +", styles["Heading3"]),
        Spacer(1, 8),
        _pdf_table([
            ["Report detail", "Value"],
            ["Business objective", session.objective or "Not specified"],
            ["Generated", date.today().strftime("%B %d, %Y")],
            ["Rows in current view", f"{result['row_count']:,}"],
            ["Columns", str(result["column_count"])],
            ["AI insight scope", insight_scope_label],
        ], styles),
        Spacer(1, 14),
        _pdf_paragraph("Executive summary", styles["Heading2"]),
        _pdf_paragraph(
            matching_insights["executive_summary"]
            if matching_insights
            else (
                "AI insights are unavailable for this filter selection. Generate insights for this view on the dashboard before downloading to include them."
                if session.insights
                else "AI insights have not been generated for this view."
            ),
            styles["BodyText"],
        ),
        _pdf_paragraph("Dataset overview", styles["Heading2"]),
        _pdf_paragraph(
            f"{result['row_count']:,} records, {result['column_count']} columns; data quality score {profile['quality_score']}/100.",
            styles["BodyText"],
        ),
    ]
    if active_filter_rows[1:]:
        story.extend([
            Spacer(1, 10),
            _pdf_paragraph("Applied dashboard filters", styles["Heading2"]),
            _pdf_table(active_filter_rows, styles),
        ])

    if visuals:
        story.extend([Spacer(1, 14), _pdf_paragraph("Dashboard visualizations", styles["Heading2"])])
        for chart_data in visuals:
            methodology = chart_data.get("methodology", {})
            story.append(KeepTogether([
                _pdf_paragraph(chart_data["title"], styles["Heading3"]),
                _pdf_chart(chart_data),
            ]))
            story.append(_pdf_table(_report_value_rows(chart_data), styles))
            if methodology.get("explanation"):
                story.append(_pdf_paragraph(methodology["explanation"], styles["BodyText"]))
            if methodology.get("formula"):
                story.append(_pdf_paragraph(f"Formula: {methodology['formula']}", styles["BodyText"]))
            story.append(Spacer(1, 12))

    story.extend([Spacer(1, 14), _pdf_paragraph("Numerical findings", styles["Heading2"])])
    if result["numeric_summary"]:
        table_data = [["Metric", "Primary value", "Formula", "Mean", "Median", "Min", "Max"]]
        for name, stats in result["numeric_summary"].items():
            table_data.append([
                name,
                stats["aggregate_value"],
                f"{stats['aggregation'].upper()}({name})",
                stats["mean"],
                stats["median"],
                stats["minimum"],
                stats["maximum"],
            ])
        story.append(_pdf_table(table_data, styles))
    else:
        story.append(_pdf_paragraph("No numerical metrics were detected.", styles["BodyText"]))

    story.extend([Spacer(1, 12), _pdf_paragraph("Categorical findings", styles["Heading2"])])
    categorical_rows = [["Column", "Category", "Count"]]
    for column, values in result["categorical_summary"].items():
        categorical_rows.extend([[column, item["value"], item["count"]] for item in values])
    if len(categorical_rows) > 1:
        story.append(_pdf_table(categorical_rows, styles))
    else:
        story.append(_pdf_paragraph("No categorical values were detected.", styles["BodyText"]))

    story.extend([Spacer(1, 12), _pdf_paragraph("Grouped findings", styles["Heading2"])])
    grouped_rows = [["Group by", "Metric", "Group", "Sum", "Mean", "Count"]]
    for evidence in result["grouped_evidence"]:
        grouped_rows.extend([
            [
                evidence["dimension"],
                evidence["metric"],
                group["group"],
                group["sum"],
                group["mean"],
                group["count"],
            ]
            for group in evidence["top_groups"]
        ])
    if len(grouped_rows) > 1:
        story.append(_pdf_table(grouped_rows, styles))
    else:
        story.append(_pdf_paragraph("No grouped findings were available.", styles["BodyText"]))

    if matching_insights:
        for heading, key in (("Insights", "insights"), ("Opportunities", "opportunities"), ("Risks", "risks"), ("Recommendations", "recommendations")):
            story.extend([Spacer(1, 12), _pdf_paragraph(heading, styles["Heading2"])])
            for item in matching_insights[key]:
                story.append(_pdf_paragraph(f"- {item}", styles["BodyText"]))
    document.build(story, onFirstPage=_pdf_footer, onLaterPages=_pdf_footer)
    buffer.seek(0)
    return StreamingResponse(
        buffer,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="mirkorio-data-plus-report.pdf"'},
    )
