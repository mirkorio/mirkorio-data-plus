import type { AnalysisResult, DashboardFilters, DatasetPage, Insights, ReportSnapshot, UploadResponse } from "@/lib/types";

function analyticsApiUrl(path: string): string {
  const configuredUrl = process.env.NEXT_PUBLIC_ANALYTICS_API_URL?.trim();
  const baseUrl = configuredUrl || (process.env.NODE_ENV === "development" ? "http://localhost:8000" : "");
  if (!baseUrl) {
    throw new Error("The analytics API URL isn't configured. Set NEXT_PUBLIC_ANALYTICS_API_URL for this deployment.");
  }
  return `${baseUrl.replace(/\/$/, "")}${path}`;
}

type ErrorPayload = { detail?: string };

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const url = analyticsApiUrl(path);
  let response: Response;
  try {
    response = await fetch(url, init);
  } catch {
    throw new Error("Couldn't reach the analytics service. Check that it is running and try again.");
  }
  if (!response.ok) {
    let message = `Request failed (${response.status}).`;
    try {
      const payload = (await response.json()) as ErrorPayload;
      if (payload.detail) message = payload.detail;
    } catch {
      // Keep the HTTP status message when the server response isn't JSON.
    }
    throw new Error(message);
  }
  return (await response.json()) as T;
}

export function uploadDataset(file: File, objective: string): Promise<UploadResponse> {
  const body = new FormData();
  body.set("file", file);
  body.set("objective", objective);
  return request<UploadResponse>("/api/upload", { method: "POST", body });
}

export function runAnalysis(analysisId: string, selectedIds: string[]): Promise<AnalysisResult> {
  return request<AnalysisResult>(`/api/analyses/${encodeURIComponent(analysisId)}/run`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ selected_cleaning_action_ids: selectedIds }),
  });
}

export function updateDashboard(analysisId: string, filters: DashboardFilters): Promise<AnalysisResult> {
  return request<AnalysisResult>(`/api/analyses/${encodeURIComponent(analysisId)}/dashboard`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(filters),
  });
}

export function getDatasetPage(analysisId: string, page: number, pageSize = 50): Promise<DatasetPage> {
  const query = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  return request<DatasetPage>(`/api/analyses/${encodeURIComponent(analysisId)}/data?${query}`);
}

export function generateInsights(analysisId: string, filters: DashboardFilters = { date_ranges: {}, categories: {} }): Promise<Insights> {
  return request<Insights>(`/api/analyses/${encodeURIComponent(analysisId)}/insights`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(filters),
  });
}

export function askQuestion(analysisId: string, question: string, filters: DashboardFilters = { date_ranges: {}, categories: {} }): Promise<{ answer: string }> {
  return request<{ answer: string }>(`/api/analyses/${encodeURIComponent(analysisId)}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, filters }),
  });
}


export async function deleteAnalysis(analysisId: string): Promise<void> {
  const url = analyticsApiUrl(`/api/analyses/${encodeURIComponent(analysisId)}`);
  let response: Response;
  try {
    response = await fetch(url, { method: "DELETE" });
  } catch {
    throw new Error("Couldn't reach the analytics service to clear this analysis.");
  }
  if (!response.ok) {
    let message = `Request failed (${response.status}).`;
    try {
      const payload = (await response.json()) as ErrorPayload;
      if (payload.detail) message = payload.detail;
    } catch {
      // Preserve the status error if the service response isn't JSON.
    }
    throw new Error(message);
  }
}

export async function downloadReport(analysisId: string, snapshot: ReportSnapshot): Promise<Blob> {
  const url = analyticsApiUrl(`/api/analyses/${encodeURIComponent(analysisId)}/report`);
  let response: Response;
  try {
    response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(snapshot),
    });
  } catch {
    throw new Error("Couldn't reach the analytics service. Check your connection and try again.");
  }
  if (!response.ok) {
    let message = `Request failed (${response.status}).`;
    try {
      const payload = (await response.json()) as ErrorPayload;
      if (payload.detail) message = payload.detail;
    } catch {
      // Keep the HTTP status message when the server response isn't JSON.
    }
    throw new Error(message);
  }
  return response.blob();
}
