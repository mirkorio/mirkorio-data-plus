export type ColumnProfile = {
  name: string;
  type: string;
  role: string;
  missing: number;
  unique: number;
  statistics?: Record<string, number | string>;
  top_values?: Array<{ value: string; count: number }>;
};

export type DatasetProfile = {
  row_count: number;
  column_count: number;
  duplicate_rows: number;
  missing_cells: number;
  outlier_cells: number;
  quality_score: number;
  columns: ColumnProfile[];
  numeric_columns: string[];
  date_columns: string[];
  categorical_columns: string[];
};

export type CleaningAction = {
  id: string;
  label: string;
  records_affected: number;
  description: string;
};

export type UploadResponse = {
  analysis_id: string;
  filename: string;
  profile: DatasetProfile;
  cleaning_actions: CleaningAction[];
  preview: {
    columns: string[];
    rows: Array<Record<string, string | number | boolean | null>>;
  };
  expires_in_minutes: number;
};

export type Chart = {
  id: string;
  type: "line" | "bar";
  display_type?: ChartDisplayType;
  source?: "generated";
  title: string;
  aggregation?: "sum" | "mean" | "count";
  x_key: string;
  data: Array<Record<string, string | number>>;
  methodology?: { label?: string; explanation: string; formula: string };
};

export type TimeSeriesSummary = {
  date_column: string;
  metric: string;
  aggregation: "sum" | "mean";
  frequency: string;
  frequency_label: string;
  points: Array<{ period: string; sum: number; mean: number; count: number }>;
};

export type AnalysisResult = {
  row_count: number;
  column_count: number;
  numeric_summary: Record<string, {
    sum: number;
    mean: number;
    aggregation: "sum" | "mean";
    aggregate_value: number;
    median: number;
    standard_deviation: number;
    minimum: number;
    maximum: number;
    p25: number;
    p75: number;
    count: number;
  }>;
  categorical_summary: Record<string, Array<{ value: string; count: number }>>;
  time_series: TimeSeriesSummary[];
  charts: Chart[];
  filter_options: DashboardFilterOptions;
  grouped_evidence: Array<{
    dimension: string;
    metric: string;
    aggregation: "sum" | "mean";
    top_groups: Array<{ group: string; sum: number; mean: number; aggregate_value: number; count: number }>;
  }>;
  cleaning_applied: Array<Record<string, string | number>>;
  profile: DatasetProfile;
};

export type DashboardFilterOptions = {
  dates: Array<{ column: string; minimum: string; maximum: string }>;
  categories: Array<{ column: string; values: string[] }>;
};

export type DashboardFilters = {
  date_ranges: Record<string, { start?: string; end?: string }>;
  categories: Record<string, string[]>;
};

export type ChartDisplayType = "bar" | "line" | "area" | "pie" | "donut" | "table";

export type ReportVisualSelection = {
  source: "generated";
  chart_id: string;
  display_type: ChartDisplayType;
};

export type ReportSnapshot = {
  filters: DashboardFilters;
  visuals: ReportVisualSelection[];
};

export type DatasetPage = {
  columns: string[];
  rows: Array<Record<string, string | number | boolean | null>>;
  page: number;
  page_size: number;
  total_rows: number;
  total_pages: number;
};

export type Insights = {
  executive_summary: string;
  insights: string[];
  opportunities: string[];
  risks: string[];
  recommendations: string[];
};

export type ChatMessage = {
  role: "user" | "assistant";
  content: string;
};
