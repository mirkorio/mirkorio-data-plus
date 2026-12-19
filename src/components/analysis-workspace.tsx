"use client";

import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import Image from "next/image";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { askQuestion, deleteAnalysis, downloadReport, generateInsights, runAnalysis, updateDashboard, uploadDataset } from "@/lib/api";
import type { AnalysisResult, ChatMessage, Chart, ChartDisplayType, DashboardFilters, Insights, ReportSnapshot, UploadResponse } from "@/lib/types";
import ThemeToggle from "@/components/theme-toggle";
import DatasetViewer from "@/components/dataset-viewer";

const MAX_FILE_BYTES = 100 * 1024 * 1024;
const numberFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
const compactNumberFormat = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 });
const phpCurrencyFormat = new Intl.NumberFormat(undefined, {
  style: "currency",
  currency: "PHP",
  minimumFractionDigits: 0,
  maximumFractionDigits: 2,
});
const compactPhpCurrencyFormat = new Intl.NumberFormat(undefined, {
  style: "currency",
  currency: "PHP",
  notation: "compact",
  maximumFractionDigits: 1,
});
const metricUnits: Record<string, { label: string; compact: string }> = {
  PHP: { label: "PHP", compact: "PHP" },
  TON: { label: "tons", compact: "t" },
  TONS: { label: "tons", compact: "t" },
  HECTARE: { label: "hectares", compact: "ha" },
  HECTARES: { label: "hectares", compact: "ha" },
};
type ChartPaletteId = "theme" | "ocean" | "sunset" | "high-contrast";
type ChartColorSettings = {
  palette?: ChartPaletteId;
  seriesColor?: string;
  categoryColors?: Record<string, string>;
};
const chartPaletteLabels: Record<ChartPaletteId, string> = {
  theme: "Theme colors",
  ocean: "Ocean",
  sunset: "Sunset",
  "high-contrast": "High contrast",
};
const chartPaletteOptions: Array<{ id: ChartPaletteId; label: string }> = [
  { id: "theme", label: chartPaletteLabels.theme },
  { id: "ocean", label: chartPaletteLabels.ocean },
  { id: "sunset", label: chartPaletteLabels.sunset },
  { id: "high-contrast", label: chartPaletteLabels["high-contrast"] },
];
const staticChartPalettes: Record<Exclude<ChartPaletteId, "theme">, string[]> = {
  ocean: ["#356e9f", "#d1844f", "#7553a7", "#b95e73", "#54749a", "#c29a45"],
  sunset: ["#c44e52", "#dd8452", "#8172b2", "#937860", "#da8bc3", "#4c72b0"],
  "high-contrast": ["#0072b2", "#d55e00", "#cc79a7", "#e69f00", "#56b4e9", "#882255"],
};
const fallbackThemePalette = ["#2e7658", "#cf8741", "#5489b4", "#9272a8", "#ba6f68", "#9a9d48"];
type Screen = "setup" | "review" | "dashboard";

function getChartPaletteColors(palette: ChartPaletteId, themeColors: string[]): string[] {
  return palette === "theme" ? themeColors : staticChartPalettes[palette];
}

function readThemeChartPalette(): string[] {
  const styles = getComputedStyle(document.documentElement);
  return fallbackThemePalette.map((fallback, index) => {
    const color = styles.getPropertyValue(`--chart-segment-${index + 1}`).trim();
    return /^#[\da-f]{6}$/i.test(color) ? color : fallback;
  });
}

function formatNumber(value: number): string { return numberFormat.format(value); }
function formatCompact(value: number | string): string { return compactNumberFormat.format(Number(value)); }
function getMetricSuffix(name: string): string | undefined {
  const tokens = name.trim().replace(/([a-z0-9])([A-Z])/g, "$1_$2").split(/[_\s]+/);
  return tokens[tokens.length - 1]?.toUpperCase();
}
function formatColumnLabel(name: string): string {
  const tokens = name.trim().replace(/([a-z0-9])([A-Z])/g, "$1_$2").split(/[_\s]+/).filter(Boolean);
  const suffix = tokens[tokens.length - 1]?.toUpperCase();
  const unit = suffix ? metricUnits[suffix] : undefined;
  const labelTokens = unit ? tokens.slice(0, -1) : tokens;
  const label = labelTokens.map((token) => {
    const upper = token.toUpperCase();
    if (["ID", "URL", "SKU", "PHP", "USD"].includes(upper)) return upper;
    return `${token.charAt(0).toUpperCase()}${token.slice(1).toLowerCase()}`;
  }).join(" ");
  return unit ? `${label} (${unit.label})` : label;
}
function formatMetricValue(name: string, value: number): string {
  const suffix = getMetricSuffix(name);
  if (suffix === "PHP") return phpCurrencyFormat.format(value);
  const unit = suffix ? metricUnits[suffix] : undefined;
  return unit ? `${formatNumber(value)} ${unit.label}` : formatNumber(value);
}
function formatCompactMetric(name: string, value: number | string): string {
  const numericValue = Number(value);
  const suffix = getMetricSuffix(name);
  if (suffix === "PHP") return compactPhpCurrencyFormat.format(numericValue);
  const unit = suffix ? metricUnits[suffix] : undefined;
  return `${formatCompact(numericValue)}${unit ? ` ${unit.compact}` : ""}`;
}
function formatChartTitle(title: string): string {
  return title.replace(/\b[A-Za-z0-9]+(?:_[A-Za-z0-9]+)+\b/g, formatColumnLabel);
}
function formatFileSize(bytes: number): string {
  return bytes >= 1024 * 1024 ? `${(bytes / (1024 * 1024)).toFixed(1)} MB` : `${(bytes / 1024).toFixed(0)} KB`;
}

function ErrorNotice({ message }: { message: string }) { return <div className="notice notice-error" role="alert">{message}</div>; }

export default function AnalysisWorkspace() {
  const [screen, setScreen] = useState<Screen>("setup");
  const [objective, setObjective] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [fileInputKey, setFileInputKey] = useState(0);
  const [upload, setUpload] = useState<UploadResponse | null>(null);
  const [selectedActions, setSelectedActions] = useState<string[]>([]);
  const [analysis, setAnalysis] = useState<AnalysisResult | null>(null);
  const [insights, setInsights] = useState<Insights | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [question, setQuestion] = useState("");
  const [error, setError] = useState("");
  const [insightsError, setInsightsError] = useState("");
  const [chatError, setChatError] = useState("");
  const [isUploading, setIsUploading] = useState(false);
  const [isRunning, setIsRunning] = useState(false);
  const [isGeneratingInsights, setIsGeneratingInsights] = useState(false);
  const [isAsking, setIsAsking] = useState(false);
  const [isDownloading, setIsDownloading] = useState(false);

  function chooseFile(nextFile: File | undefined) {
    setError("");
    if (!nextFile) return;
    if (nextFile.size > MAX_FILE_BYTES) { setFile(null); setError("Files must be 100 MB or smaller. Choose a smaller CSV or XLSX file."); return; }
    setFile(nextFile);
  }

  async function handleUpload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError("");
    if (!file) { setError("Choose a CSV or XLSX file to continue."); return; }
    if (file.size > MAX_FILE_BYTES) { setError("Files must be 100 MB or smaller."); return; }
    setIsUploading(true);
    try {
      const uploaded = await uploadDataset(file, objective.trim());
      setUpload(uploaded); setSelectedActions([]); setAnalysis(null); setInsights(null); setMessages([]);
      setInsightsError(""); setChatError(""); setScreen("review");
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Upload failed. Try again."); }
    finally { setIsUploading(false); }
  }

  async function handleRunAnalysis() {
    if (!upload) return;
    setError(""); setInsightsError(""); setInsights(null); setIsRunning(true);
    try {
      const result = await runAnalysis(upload.analysis_id, selectedActions);
      setAnalysis(result); setMessages([]); setScreen("dashboard"); setIsRunning(false); setIsGeneratingInsights(true);
      try { setInsights(await generateInsights(upload.analysis_id)); }
      catch (caught) { setInsightsError(caught instanceof Error ? caught.message : "Gemini could not generate insights."); }
      finally { setIsGeneratingInsights(false); }
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Analysis failed. Try again."); }
    finally { setIsRunning(false); }
  }

  function toggleAction(actionId: string) {
    setSelectedActions((current) => current.includes(actionId) ? current.filter((id) => id !== actionId) : [...current, actionId]);
  }

  async function generateInsightsForFilters(filters: DashboardFilters = { date_ranges: {}, categories: {} }) {
    if (!upload) return;
    setInsightsError(""); setIsGeneratingInsights(true);
    try { setInsights(await generateInsights(upload.analysis_id, filters)); }
    catch (caught) { setInsightsError(caught instanceof Error ? caught.message : "Gemini could not generate insights."); }
    finally { setIsGeneratingInsights(false); }
  }

  async function retryInsights(filters: DashboardFilters = { date_ranges: {}, categories: {} }) {
    await generateInsightsForFilters(filters);
  }

  async function submitQuestion(event: FormEvent<HTMLFormElement>, filters: DashboardFilters = { date_ranges: {}, categories: {} }) {
    event.preventDefault();
    if (!upload || !question.trim()) return;
    setChatError(""); setIsAsking(true);
    const submittedQuestion = question.trim();
    try {
      const response = await askQuestion(upload.analysis_id, submittedQuestion, filters);
      setMessages((current) => [...current, { role: "user", content: submittedQuestion }, { role: "assistant", content: response.answer }]);
      setQuestion("");
    } catch (caught) { setChatError(caught instanceof Error ? caught.message : "Gemini couldn't answer that question."); }
    finally { setIsAsking(false); }
  }

  async function applyFilterScope(filters: DashboardFilters) {
    setMessages([]);
    setChatError("");
    setInsights(null);
    await generateInsightsForFilters(filters);
  }

  async function handleDownloadReport(snapshot: ReportSnapshot) {
    if (!upload) return;
    setError(""); setIsDownloading(true);
    try {
      const blob = await downloadReport(upload.analysis_id, snapshot);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url; anchor.download = "mirkorio-data-plus-report.pdf"; anchor.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "The report couldn't be downloaded."); }
    finally { setIsDownloading(false); }
  }

  async function startOver() {
    let cleanupWarning = "";
    if (upload) {
      try { await deleteAnalysis(upload.analysis_id); }
      catch { cleanupWarning = "The previous analysis could not be cleared now and will expire after 60 minutes of inactivity."; }
    }
    setScreen("setup"); setObjective(""); setFile(null); setFileInputKey((key) => key + 1);
    setUpload(null); setSelectedActions([]); setAnalysis(null); setInsights(null); setMessages([]);
    setError(cleanupWarning); setInsightsError(""); setChatError("");
  }

  const header = <div className="header-shell">
    <header className="site-header">
      <a className="brand" href="#main-content" aria-label="Mirkorio Data + home">
        <Image className="brand-wordmark" src="/mirkorio-data-plus-wordmark.svg" alt="" width={460} height={90} priority />
      </a>
      <div className="header-actions">
        {screen === "dashboard" && <button className="button button-quiet header-review" type="button" onClick={() => setScreen("review")}>Review data</button>}
        {upload && <span className="header-file" title={upload.filename}><span aria-hidden="true" />{upload.filename}</span>}
        <ThemeToggle />
        {upload && <button className="button button-secondary header-new" type="button" aria-label="Start a new analysis" onClick={startOver} disabled={isUploading || isRunning || isGeneratingInsights}>
          <span className="header-new-full">New analysis</span><span className="header-new-short" aria-hidden="true">New</span>
        </button>}
      </div>
    </header>
  </div>;

  return <div className="app-shell">
    <a className="skip-link" href="#main-content">Skip to content</a>
    {header}
    <main className={`workspace ${screen === "dashboard" ? "workspace-dashboard" : ""}`} id="main-content" tabIndex={-1}>
      {screen !== "dashboard" && <SetupScreen screen={screen} objective={objective} file={file} fileInputKey={fileInputKey} upload={upload}
        selectedActions={selectedActions} hasAnalysis={Boolean(analysis)} onBackToResults={() => setScreen("dashboard")} isUploading={isUploading} isRunning={isRunning} isGeneratingInsights={isGeneratingInsights}
        error={error} onObjectiveChange={setObjective} onChooseFile={chooseFile} onUpload={handleUpload} onToggleAction={toggleAction}
        onRunAnalysis={handleRunAnalysis} onNewAnalysis={startOver} />}
      {analysis && upload && <div hidden={screen !== "dashboard"}><ResultsDashboard
        isVisible={screen === "dashboard"} upload={upload} objective={objective} analysis={analysis} insights={insights} messages={messages} question={question}
        error={error} insightsError={insightsError} chatError={chatError} isGeneratingInsights={isGeneratingInsights}
        isAsking={isAsking} isDownloading={isDownloading} onRetryInsights={retryInsights} onQuestionChange={setQuestion}
        onSubmitQuestion={submitQuestion} onFilterScopeChange={applyFilterScope} onDownloadReport={handleDownloadReport} /></div>}
    </main>
    <div className="footer-shell">
      <footer className="site-footer">
        <span className="footer-brand"><Image className="footer-wordmark" src="/mirkorio-data-plus-wordmark.svg" alt="Mirkorio Data +" width={460} height={90} /></span>
        <span className="footer-message"><span className="footer-status" aria-hidden="true" />Clear evidence for better decisions.</span>
      </footer>
    </div>
  </div>;
}

function SetupScreen({
  screen, objective, file, fileInputKey, upload, selectedActions, hasAnalysis, onBackToResults, isUploading, isRunning, isGeneratingInsights, error,
  onObjectiveChange, onChooseFile, onUpload, onToggleAction, onRunAnalysis, onNewAnalysis,
}: {
  screen: Screen; objective: string; file: File | null; fileInputKey: number; upload: UploadResponse | null;
  selectedActions: string[]; hasAnalysis: boolean; onBackToResults: () => void; isUploading: boolean; isRunning: boolean; isGeneratingInsights: boolean; error: string;
  onObjectiveChange: (value: string) => void; onChooseFile: (file: File | undefined) => void;
  onUpload: (event: FormEvent<HTMLFormElement>) => void; onToggleAction: (actionId: string) => void;
  onRunAnalysis: () => void; onNewAnalysis: () => void;
}) {
  const reviewing = screen === "review" && upload !== null;
  return <>
    <nav className="step-navigation" aria-label="Analysis steps">
      <span className={!reviewing ? "step-current" : "step-complete"}><span>1</span> Dataset setup</span>
      <span className={reviewing ? "step-current" : "step-upcoming"}><span>2</span> Review &amp; analyze</span>
    </nav>
    <section className="screen-heading">
      <p className="eyebrow">{reviewing ? "DATASET REVIEW" : "START AN ANALYSIS"}</p>
      <h1>{reviewing ? "Check the data before analysis" : "What do you need to understand?"}</h1>
      <p>{reviewing ? "Review detected fields and choose any cleaning actions before running your analysis." : "Upload a spreadsheet and describe the decision or question you want the data to inform."}</p>
    </section>
    <div className="setup-layout">
      <div className="setup-main">
        <form className="surface upload-form" onSubmit={onUpload}>
          <div className="form-field">
            <label htmlFor="objective">Business question</label>
            <p className="field-help">Use a specific question. For example: Which products and regions are driving profit?</p>
            <textarea id="objective" value={objective} onChange={(event) => onObjectiveChange(event.target.value)}
              placeholder="What would you like to learn from this dataset?" minLength={3} maxLength={500} rows={4}
              required disabled={Boolean(upload) || isUploading} aria-describedby="objective-count" />
            <span className="character-count" id="objective-count">{objective.length}/500</span>
          </div>
          <div className="form-field">
            <label htmlFor="dataset">Spreadsheet</label><p className="field-help">CSV or Excel (.xlsx), up to 100 MB.</p>
            <label className={`file-drop ${file ? "file-drop-selected" : ""}`} htmlFor="dataset"
              onDragOver={(event) => event.preventDefault()} onDrop={(event) => { event.preventDefault(); onChooseFile(event.dataTransfer.files[0]); }}>
              <span className="file-drop-icon" aria-hidden="true">+</span>
              <span className="file-drop-copy"><strong>{file ? file.name : "Choose a file or drop it here"}</strong>
                <small>{file ? `${formatFileSize(file.size)} - Ready to upload` : "CSV or XLSX - Maximum 100 MB"}</small></span>
              <span className="button button-secondary browse-button">Browse</span>
              <input key={fileInputKey} id="dataset" type="file" accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                onChange={(event) => onChooseFile(event.target.files?.[0])} disabled={Boolean(upload) || isUploading} />
            </label>
          </div>
          {!upload ? <button className="button button-primary upload-submit" type="submit" disabled={isUploading || objective.trim().length < 3}>
            {isUploading ? <><span className="spinner" aria-hidden="true" /> Reading spreadsheet...</> : <>Review dataset <span aria-hidden="true">&rarr;</span></>}
          </button> : <div className="upload-confirmation" role="status">
            <span className="confirmation-mark" aria-hidden="true">?</span><span><strong>Dataset ready for review</strong><small>{upload.filename}</small></span>
            <button className="button button-quiet" type="button" onClick={onNewAnalysis} disabled={isRunning || isGeneratingInsights}>Choose another file</button>
          </div>}
          {error && !upload && <ErrorNotice message={error} />}
        </form>
        {reviewing && <DataReview upload={upload} selectedActions={selectedActions} isRunning={isRunning}
          isGeneratingInsights={isGeneratingInsights} hasAnalysis={hasAnalysis} error={error} onToggleAction={onToggleAction} onRunAnalysis={onRunAnalysis} onBackToResults={onBackToResults} />}
      </div>
      <aside className="setup-aside">
        <section className="surface process-card" aria-labelledby="process-title">
          <p className="eyebrow">HOW IT WORKS</p><h2 id="process-title">Your analysis, step by step</h2>
          <ol className="process-list">
            <li className="process-active"><span>1</span><div><strong>Describe the question</strong><small>Tell us what you want the analysis to help answer.</small></div></li>
            <li className={reviewing ? "process-active" : ""}><span>2</span><div><strong>Review the dataset</strong><small>Check detected fields and choose optional cleaning.</small></div></li>
            <li><span>3</span><div><strong>Explore the findings</strong><small>See computed measures, charts, and evidence-based insights.</small></div></li>
          </ol>
        </section>
        <PrivacyNotice />
      </aside>
    </div>
  </>;
}

function DataReview({ upload, selectedActions, isRunning, isGeneratingInsights, hasAnalysis, error, onToggleAction, onRunAnalysis, onBackToResults }: {
  upload: UploadResponse; selectedActions: string[]; isRunning: boolean; isGeneratingInsights: boolean; hasAnalysis: boolean; error: string;
  onToggleAction: (actionId: string) => void; onRunAnalysis: () => void; onBackToResults: () => void;
}) {
  return <section className="surface data-review" aria-labelledby="review-title">
    <div className="section-heading"><div><p className="eyebrow">DATA QUALITY</p><h2 id="review-title">{upload.filename}</h2></div>
      <div className="quality-summary"><span className="quality-badge">{upload.profile.quality_score}/100 quality</span>
        <CalculationHelp explanation="A 0-100 heuristic that subtracts weighted penalties for missing cells and duplicate rows. It is not a statistical confidence score."
          formula="MAX(0, ROUND(100 - 55 × missing_cells/(rows × columns) - 35 × duplicate_rows/rows))" /></div></div>
    <div className="quality-bar" role="progressbar" aria-label="Data quality score" aria-valuenow={upload.profile.quality_score} aria-valuemin={0} aria-valuemax={100}><span style={{ width: `${upload.profile.quality_score}%` }} /></div>
    <div className="quality-facts">
      <QualityFact value={formatNumber(upload.profile.row_count)} label="Rows" explanation="Number of records detected in the analyzed worksheet." formula="COUNT(rows)" />
      <QualityFact value={String(upload.profile.column_count)} label="Columns" explanation="Number of fields detected in the analyzed worksheet." formula="COUNT(columns)" />
      <QualityFact value={formatNumber(upload.profile.duplicate_rows)} label="Duplicates" explanation="Rows exactly matching an earlier row across every column." formula="COUNT(rows) - COUNT(DISTINCT complete rows)" />
      <QualityFact value={formatNumber(upload.profile.missing_cells)} label="Missing values" explanation="Blank or null cells counted across all fields and rows." formula="SUM(column missing-value counts)" />
      <QualityFact value={formatNumber(upload.profile.outlier_cells)} label="Potential outliers" explanation="Numeric values outside 1.5 times the interquartile range from the first or third quartile." formula="x < Q1 - 1.5 × (Q3 - Q1) OR x > Q3 + 1.5 × (Q3 - Q1)" />
    </div>
    {upload.cleaning_actions.length > 0 ? <div className="cleaning-panel">
      <div className="section-heading cleaning-heading"><div><h3>Suggested cleaning</h3><p>Choose changes to apply. Your original uploaded file remains unchanged.</p></div>
        <span className="count-badge">{upload.cleaning_actions.length} available</span></div>
      <div className="cleaning-options">{upload.cleaning_actions.map((action) => <label className="cleaning-option" key={action.id}>
        <input type="checkbox" checked={selectedActions.includes(action.id)} onChange={() => onToggleAction(action.id)} disabled={hasAnalysis} />
        <span className="custom-check" aria-hidden="true">?</span><span className="cleaning-option-copy"><strong>{action.label}</strong><small>{action.description}</small></span>
        <span className="affected-count">{formatNumber(action.records_affected)} affected</span>
      </label>)}</div>
    </div> : <div className="all-clear"><span className="all-clear-mark" aria-hidden="true">✓</span>
      <div><strong>Ready to analyze as-is</strong><p>No cleaning suggestions are needed for this dataset.</p></div></div>}
    <div className="column-list"><h3>Detected fields</h3><div className="column-chips">{upload.profile.columns.map((column) =>
      <span className="column-chip" key={column.name}><span className={`type-dot type-${column.type}`} aria-hidden="true" />{column.name}<small>{column.type}</small></span>)}</div></div>
    <DatasetViewer analysisId={upload.analysis_id} rowCount={upload.profile.row_count} dateColumns={upload.profile.date_columns} />
    {hasAnalysis ? <button className="button button-primary run-button" type="button" onClick={onBackToResults}>Return to results <span aria-hidden="true">&rarr;</span></button> :
      <button className="button button-primary run-button" type="button" onClick={onRunAnalysis} disabled={isRunning || isGeneratingInsights}>
        {isRunning ? <><span className="spinner" aria-hidden="true" /> Calculating results...</> : <>Run analysis <span aria-hidden="true">&rarr;</span></>}
      </button>}
    {isGeneratingInsights && <span className="visually-hidden" role="status">Analysis complete. Preparing optional AI insights.</span>}
    {error && <ErrorNotice message={error} />}
  </section>;
}

function QualityFact({ value, label, explanation, formula }: {
  value: string; label: string; explanation: string; formula: string;
}) {
  return <div className="quality-fact"><strong>{value}</strong><span>{label}</span>
    <CalculationHelp explanation={explanation} formula={formula} />
  </div>;
}

function PrivacyNotice() {
  return <section className="privacy-notice" aria-labelledby="privacy-title">
    <span className="privacy-icon" aria-hidden="true">i</span>
    <div><h2 id="privacy-title">Keep private data out</h2><p>This public tool temporarily holds your file in memory for up to 60 minutes of inactivity. The full-data viewer loads worksheet pages into your browser when requested. Gemini receives your objective and computed summaries (including some category labels), never full rows.</p></div>
  </section>;
}

function getAppliedFilterChips(filters: DashboardFilters): Array<{ key: string; label: string; title: string }> {
  const chips = Object.entries(filters.date_ranges)
    .filter(([, range]) => range.start || range.end)
    .map(([column, range]) => {
      const bounds = [range.start ? `from ${range.start}` : "", range.end ? `through ${range.end}` : ""].filter(Boolean).join(" · ");
      return { key: `date-${column}`, label: `${formatColumnLabel(column)}: ${bounds}`, title: `${formatColumnLabel(column)}: ${bounds}` };
    });
  for (const [column, values] of Object.entries(filters.categories)) {
    if (!values.length) continue;
    const shownValues = values.slice(0, 2).join(", ");
    const extraCount = values.length - 2;
    const label = `${formatColumnLabel(column)}: ${shownValues}${extraCount > 0 ? ` +${extraCount}` : ""}`;
    chips.push({ key: `category-${column}`, label, title: `${formatColumnLabel(column)}: ${values.join(", ")}` });
  }
  return chips;
}

function ResultsDashboard({
  isVisible, upload, objective, analysis, insights, messages, question, error, insightsError, chatError,
  isGeneratingInsights, isAsking, isDownloading, onRetryInsights, onQuestionChange, onSubmitQuestion, onFilterScopeChange, onDownloadReport,
}: {
  isVisible: boolean; upload: UploadResponse; objective: string; analysis: AnalysisResult; insights: Insights | null; messages: ChatMessage[];
  question: string; error: string; insightsError: string; chatError: string; isGeneratingInsights: boolean;
  isAsking: boolean; isDownloading: boolean; onRetryInsights: (filters: DashboardFilters) => void; onQuestionChange: (value: string) => void;
  onSubmitQuestion: (event: FormEvent<HTMLFormElement>, filters: DashboardFilters) => void;
  onFilterScopeChange: (filters: DashboardFilters) => void; onDownloadReport: (snapshot: ReportSnapshot) => void;
}) {
  const [displayAnalysis, setDisplayAnalysis] = useState(analysis);
  const [activeFilters, setActiveFilters] = useState<DashboardFilters>({ date_ranges: {}, categories: {} });
  const [draftFilters, setDraftFilters] = useState<DashboardFilters>({ date_ranges: {}, categories: {} });
  const [isFiltering, setIsFiltering] = useState(false);
  const [filterError, setFilterError] = useState("");
  const [isFilterPanelOpen, setIsFilterPanelOpen] = useState(false);
  const [categorySearch, setCategorySearch] = useState<Record<string, string>>({});
  const filterPanelCloseRef = useRef<HTMLButtonElement>(null);
  const filterPanelRef = useRef<HTMLElement>(null);
  const filterPanelToggleRef = useRef<HTMLButtonElement>(null);
  const [displayTypes, setDisplayTypes] = useState<Record<string, ChartDisplayType>>({});
  const [hiddenChartIds, setHiddenChartIds] = useState<string[]>([]);
  const [hiddenMeasureNames, setHiddenMeasureNames] = useState<string[]>([]);
  const [chartOrder, setChartOrder] = useState<string[]>(analysis.charts.map((chart) => chart.id));
  const [wideChartIds, setWideChartIds] = useState<string[]>(analysis.charts
    .filter((chart) => chart.type === "line").map((chart) => chart.id));
  const [chartPalette, setChartPalette] = useState<ChartPaletteId>("theme");
  const [themeChartPalette, setThemeChartPalette] = useState(() =>
    typeof window === "undefined" ? fallbackThemePalette : readThemeChartPalette());
  const [chartColorSettings, setChartColorSettings] = useState<Record<string, ChartColorSettings>>({});
  const metrics = Object.entries(displayAnalysis.numeric_summary);
  const visibleMetrics = metrics.filter(([name]) => !hiddenMeasureNames.includes(name));
  const activeFilterCount = Object.values(activeFilters.date_ranges).filter(({ start, end }) => start || end).length
    + Object.values(activeFilters.categories).filter((values) => values.length > 0).length;
  const appliedFilterChips = getAppliedFilterChips(activeFilters);
  const hasPendingFilters = !filtersMatch(activeFilters, draftFilters);
  const hasInvalidDateRange = displayAnalysis.filter_options.dates.some((filter) => {
    const { start, end } = draftFilters.date_ranges[filter.column] ?? {};
    return Boolean(start && end && start > end);
  });
  const orderedCharts = [...displayAnalysis.charts].sort((left, right) => {
    const leftIndex = chartOrder.indexOf(left.id);
    const rightIndex = chartOrder.indexOf(right.id);
    return (leftIndex < 0 ? Number.MAX_SAFE_INTEGER : leftIndex) - (rightIndex < 0 ? Number.MAX_SAFE_INTEGER : rightIndex);
  });
  const visibleCharts = orderedCharts.filter((chart) => !hiddenChartIds.includes(chart.id));
  const shownVisualCount = displayAnalysis.charts.filter((chart) => !hiddenChartIds.includes(chart.id)).length;

  useEffect(() => {
    function updateThemePalette() {
      setThemeChartPalette(readThemeChartPalette());
    }
    updateThemePalette();
    const observer = new MutationObserver(updateThemePalette);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "data-accent"] });
    return () => observer.disconnect();
  }, []);

  const closeFilterPanel = useCallback(() => {
    setIsFilterPanelOpen(false);
    if (window.matchMedia("(max-width: 900px)").matches) {
      window.requestAnimationFrame(() => filterPanelToggleRef.current?.focus());
    }
  }, []);

  useEffect(() => {
    if (!isFilterPanelOpen) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    filterPanelCloseRef.current?.focus();
    function handlePanelKeyboard(event: KeyboardEvent) {
      if (event.key === "Escape") {
        closeFilterPanel();
        return;
      }
      if (event.key !== "Tab" || !filterPanelRef.current) return;
      const focusable = Array.from(filterPanelRef.current.querySelectorAll<HTMLElement>(
        'button:not([disabled]), input:not([disabled]), select:not([disabled]), summary, [href], [tabindex]:not([tabindex="-1"])',
      ));
      if (focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
    document.addEventListener("keydown", handlePanelKeyboard);
    return () => {
      document.body.style.overflow = previousOverflow;
      document.removeEventListener("keydown", handlePanelKeyboard);
    };
  }, [isFilterPanelOpen, closeFilterPanel]);

  async function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFilterError("");
    setIsFiltering(true);
    try {
      const result = await updateDashboard(upload.analysis_id, draftFilters);
      setDisplayAnalysis(result);
      setActiveFilters(draftFilters);
      await onFilterScopeChange(draftFilters);
      closeFilterPanel();
    } catch (caught) {
      setFilterError(caught instanceof Error ? caught.message : "The dashboard filters could not be applied.");
    } finally {
      setIsFiltering(false);
    }
  }

  function clearFilters() {
    const emptyFilters: DashboardFilters = { date_ranges: {}, categories: {} };
    setDraftFilters(emptyFilters);
    setActiveFilters(emptyFilters);
    setDisplayAnalysis(analysis);
    setFilterError("");
    void onFilterScopeChange(emptyFilters);
  }

  function resetDraftFilters() {
    setDraftFilters({ date_ranges: {}, categories: {} });
    setFilterError("");
  }

  function makeReportSnapshot(): ReportSnapshot {
    return {
      filters: activeFilters,
      visuals: visibleCharts.map((chart) => {
        const displayType = displayTypes[chart.id] ?? chart.display_type ?? chart.type;
        return { source: "generated" as const, chart_id: chart.id, display_type: displayType };
      }),
    };
  }

  function updateDateFilter(column: string, boundary: "start" | "end", value: string) {
    setDraftFilters((current) => {
      const dateRanges = { ...current.date_ranges };
      const range = { ...dateRanges[column] };
      if (value) range[boundary] = value;
      else delete range[boundary];
      if (range.start || range.end) dateRanges[column] = range;
      else delete dateRanges[column];
      return { ...current, date_ranges: dateRanges };
    });
  }

  function updateCategorySelection(column: string, values: string[], selected: boolean) {
    setDraftFilters((current) => {
      const categories = { ...current.categories };
      const nextValues = new Set(categories[column] ?? []);
      for (const value of values) {
        if (selected) nextValues.add(value);
        else nextValues.delete(value);
      }
      if (nextValues.size) categories[column] = Array.from(nextValues);
      else delete categories[column];
      return { ...current, categories };
    });
  }

  function toggleChartVisibility(chartId: string, visible: boolean) {
    setHiddenChartIds((current) => visible
      ? current.filter((id) => id !== chartId)
      : current.includes(chartId) ? current : [...current, chartId]);
  }

  function toggleMeasureVisibility(name: string, visible: boolean) {
    setHiddenMeasureNames((current) => visible
      ? current.filter((hiddenName) => hiddenName !== name)
      : current.includes(name) ? current : [...current, name]);
  }

  function resetChartColorSettings(chartId: string) {
    setChartColorSettings((current) => {
      const next = { ...current };
      delete next[chartId];
      return next;
    });
  }

  function moveChart(chartId: string, direction: -1 | 1) {
    const index = visibleCharts.findIndex((chart) => chart.id === chartId);
    const destination = index + direction;
    if (index < 0 || destination < 0 || destination >= visibleCharts.length) return;
    const currentId = visibleCharts[index].id;
    const neighborId = visibleCharts[destination].id;
    setChartOrder((current) => {
      const next = [...current];
      const currentIndex = next.indexOf(currentId);
      const neighborIndex = next.indexOf(neighborId);
      if (currentIndex < 0 || neighborIndex < 0) return current;
      [next[currentIndex], next[neighborIndex]] = [next[neighborIndex], next[currentIndex]];
      return next;
    });
  }

  function toggleChartWidth(chartId: string) {
    setWideChartIds((current) => current.includes(chartId)
      ? current.filter((id) => id !== chartId)
      : [...current, chartId]);
  }

  return <div className="dashboard-layout">
    {isFilterPanelOpen && <button className="filter-panel-backdrop" type="button" aria-label="Close filters" onClick={closeFilterPanel} />}
    <aside ref={filterPanelRef} className={`filter-sidebar ${isFilterPanelOpen ? "filter-sidebar-open" : ""}`} id="dashboard-filter-panel"
      aria-labelledby="dashboard-filter-title" role={isFilterPanelOpen ? "dialog" : undefined} aria-modal={isFilterPanelOpen ? true : undefined}>
      <div className="filter-sidebar-header">
        <div><p className="eyebrow">EXPLORE</p><h2 id="dashboard-filter-title">Filters</h2></div>
        <button ref={filterPanelCloseRef} className="button button-quiet filter-panel-close" type="button" onClick={closeFilterPanel}>Close</button>
      </div>
      {(displayAnalysis.filter_options.dates.length > 0 || displayAnalysis.filter_options.categories.length > 0) ? <>
        <form className="dashboard-filter-form" onSubmit={applyFilters}>
          <div className="filter-sidebar-content">
            {activeFilterCount > 0 && <div className="active-filter-summary"><strong>{activeFilterCount}</strong><span>{activeFilterCount === 1 ? "active filter" : "active filters"}</span></div>}
            {displayAnalysis.filter_options.dates.map((filter) => {
              const range = draftFilters.date_ranges[filter.column] ?? {};
              const invalidRange = Boolean(range.start && range.end && range.start > range.end);
              return <fieldset className="filter-field filter-date-field" key={filter.column}>
              <legend>{formatColumnLabel(filter.column)}</legend>
              <label>From <input type="date" min={filter.minimum} max={filter.maximum}
                aria-invalid={invalidRange}
                value={range.start ?? ""}
                onChange={(event) => updateDateFilter(filter.column, "start", event.target.value)} /></label>
              <label>To <input type="date" min={filter.minimum} max={filter.maximum}
                aria-invalid={invalidRange}
                value={range.end ?? ""}
                onChange={(event) => updateDateFilter(filter.column, "end", event.target.value)} /></label>
              {invalidRange && <small className="filter-validation" role="alert">Start date must be on or before the end date.</small>}
            </fieldset>;
            })}
            {displayAnalysis.filter_options.categories.map((filter, filterIndex) => {
              const selectedValues = draftFilters.categories[filter.column] ?? [];
              const query = categorySearch[filter.column] ?? "";
              const fieldLabel = formatColumnLabel(filter.column);
              const visibleValues = filter.values.filter((value) => value.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));
              const searchId = `filter-search-${filterIndex}`;
              return <details className="filter-field filter-category" key={filter.column} open={filterIndex === 0}>
                <summary className="filter-category-summary">
                  <span>{fieldLabel}</span>
                  <span className="filter-selection-count">{selectedValues.length} selected</span>
                </summary>
                <div className="filter-category-content">
                  <label className="filter-search-label" htmlFor={searchId}>Search {fieldLabel}</label>
                  <input id={searchId} className="filter-search" type="search" value={query}
                    placeholder={`Find ${fieldLabel.toLocaleLowerCase()}...`}
                    onKeyDown={(event) => { if (event.key === "Enter") event.preventDefault(); }}
                    onChange={(event) => setCategorySearch((current) => ({ ...current, [filter.column]: event.target.value }))} />
                  <div className="filter-category-actions">
                    <button className="filter-text-button" type="button" disabled={visibleValues.length === 0}
                      onClick={() => updateCategorySelection(filter.column, visibleValues, true)}>Select visible</button>
                    <button className="filter-text-button" type="button" disabled={selectedValues.length === 0}
                      onClick={() => updateCategorySelection(filter.column, filter.values, false)}>Clear</button>
                  </div>
                  <div className="filter-checkbox-list" role="group" aria-labelledby={`${searchId}-legend`}>
                    <span className="visually-hidden" id={`${searchId}-legend`}>{fieldLabel} options</span>
                    {visibleValues.length > 0 ? visibleValues.map((value) => {
                      const valueIndex = filter.values.indexOf(value);
                      return <label className="filter-checkbox-option" key={value} htmlFor={`${searchId}-option-${valueIndex}`}>
                        <input id={`${searchId}-option-${valueIndex}`} type="checkbox" checked={selectedValues.includes(value)}
                          onChange={(event) => updateCategorySelection(filter.column, [value], event.target.checked)} />
                        <span className="filter-checkbox-indicator" aria-hidden="true" />
                        <span>{value || "(empty)"}</span>
                      </label>;
                    }) : <p className="filter-no-options">No matching values.</p>}
                  </div>
                </div>
              </details>;
            })}
            {filterError && <ErrorNotice message={filterError} />}
            {activeFilterCount > 0 && <p className="filter-scope-note">Showing {displayAnalysis.row_count.toLocaleString()} of {analysis.row_count.toLocaleString()} rows</p>}
          </div>
          <div className="filter-actions">
            {hasPendingFilters && <span className="filter-unsaved-note" role="status">Changes not applied</span>}
            <button className="button button-primary" type="submit" disabled={isFiltering || !hasPendingFilters || hasInvalidDateRange}>
              {isFiltering ? <><span className="spinner" aria-hidden="true" /> Updating...</> : "Apply filters"}
            </button>
            <button className="button button-secondary" type="button" onClick={resetDraftFilters}
              disabled={isFiltering || (!hasPendingFilters && activeFilterCount === 0)}>Clear all</button>
            {isFiltering && <span role="status">Recalculating...</span>}
          </div>
        </form>
      </> : <p className="empty-list">No supported date or category fields were detected.</p>}
    </aside>
    <div className="dashboard">
    <div className="dashboard-heading">
      <div className="dashboard-title"><p className="eyebrow">ANALYSIS DASHBOARD</p><h1>Results overview</h1>
        <p className="dashboard-objective"><span title={upload.filename}>{upload.filename}</span><span aria-hidden="true"> / </span>{upload.profile.row_count.toLocaleString()} source rows</p>
        <blockquote className="objective-quote">{objective}</blockquote></div>
      <div className="dashboard-heading-actions">
        <button ref={filterPanelToggleRef} className="button button-secondary filter-panel-toggle" type="button" aria-controls="dashboard-filter-panel"
          aria-expanded={isFilterPanelOpen} onClick={() => setIsFilterPanelOpen(true)}>
          Filters{activeFilterCount > 0 ? <span className="filter-toggle-count">{activeFilterCount}</span> : null}
        </button>
        <button className="button button-secondary" type="button" onClick={() => onDownloadReport(makeReportSnapshot())}
          disabled={isDownloading || visibleCharts.length > 20}>
          {isDownloading ? <><span className="spinner" aria-hidden="true" /> Preparing report...</> : <>Download report <span aria-hidden="true">&darr;</span></>}
        </button>
      </div>
    </div>
    {activeFilterCount > 0 && <div className="dashboard-scope-summary" role="status" aria-label="Applied filter summary">
      <div className="scope-summary-heading"><strong>Filtered view</strong>
        <span>{displayAnalysis.row_count.toLocaleString()} of {analysis.row_count.toLocaleString()} rows</span></div>
      <div className="scope-filter-chips">
        {appliedFilterChips.slice(0, 3).map((chip) => <span className="scope-filter-chip" key={chip.key} title={chip.title}>{chip.label}</span>)}
        {appliedFilterChips.length > 3 && <span className="scope-filter-chip scope-filter-more">+{appliedFilterChips.length - 3} more filters</span>}
      </div>
      <button className="button button-secondary scope-adjust-button" type="button" onClick={() => setIsFilterPanelOpen(true)}>Adjust filters</button>
    </div>}
    {visibleCharts.length > 20 && <p className="section-description">Hide some visuals to download a report; reports support up to 20 visible charts.</p>}
    {error && <ErrorNotice message={error} />}
    <section className="dashboard-kpis" aria-label="Analysis summary">
      <KpiCard label="Records analyzed" value={formatNumber(displayAnalysis.row_count)} note={activeFilterCount ? "After filters and cleaning" : "After selected cleaning"}
        explanation="Number of dataset rows remaining after selected cleaning actions and dashboard filters." formula="COUNT(rows)" />
      <KpiCard label="Data quality" value={displayAnalysis.row_count ? `${displayAnalysis.profile.quality_score}/100` : "n/a"} note="Completeness and duplicates"
        explanation="A 0-100 heuristic that penalizes missing cells and duplicate rows. It is not a statistical confidence score."
        formula="MAX(0, ROUND(100 - 55 × missing_cells/(rows × columns) - 35 × duplicate_rows/rows))" />
      <KpiCard label="Measures found" value={String(metrics.length)} note="Numeric fields analyzed"
        explanation="Numeric columns classified as measures; identifier columns are excluded." formula="COUNT(numeric columns where role = measure)" />
      <KpiCard label="Date trends" value={String(displayAnalysis.time_series.length)} note="Computed time series"
        explanation="Date-and-measure time series with at least one valid date and numeric value."
        formula="COUNT(valid (date column, measure) time series)" />
    </section>
    <section className="dashboard-section" aria-labelledby="measures-title">
      <div className="section-heading measure-section-heading"><div><p className="eyebrow">COMPUTED FROM YOUR DATA</p><h2 id="measures-title">Key measures</h2></div>
        {metrics.length > 0 && <details className="measure-manager">
          <summary>More measures ({visibleMetrics.length} of {metrics.length} shown)</summary>
          <div className="measure-manager-list">{metrics.map(([name]) => <label key={name}>
            <input type="checkbox" checked={!hiddenMeasureNames.includes(name)}
              onChange={(event) => toggleMeasureVisibility(name, event.target.checked)} />
            <span>{formatColumnLabel(name)}</span>
          </label>)}</div>
        </details>}
      </div>
      {visibleMetrics.length > 0 ? <div className="measure-grid">{visibleMetrics.map(([name, stats]) =>
        <article className="measure-card" key={name}><div className="measure-card-heading">
          <span className="measure-name">{formatColumnLabel(name)}</span>
          <button className="button button-quiet measure-hide-button" type="button"
            aria-label={`Hide ${formatColumnLabel(name)} measure`} onClick={() => toggleMeasureVisibility(name, false)}>Hide</button>
        </div><strong>{formatMetricValue(name, stats.aggregate_value)}</strong>
          <span className="measure-method">{stats.aggregation === "sum" ? "Total" : "Average"} - {formatNumber(stats.count)} values
            <CalculationHelp explanation="Computed from non-missing values in the current dashboard view." formula={`${stats.aggregation.toUpperCase()}(${name})`} /></span>
          <div className="measure-detail"><span>Median <strong>{formatMetricValue(name, stats.median)}</strong></span>
            <span>Range <strong>{formatMetricValue(name, stats.minimum)} to {formatMetricValue(name, stats.maximum)}</strong></span></div>
        </article>)}</div> : metrics.length > 0
        ? <div className="measure-empty-state"><EmptyState title="All measures are hidden" description="Choose measures above or show all to bring these cards back." />
          <button className="button button-secondary" type="button" onClick={() => setHiddenMeasureNames([])}>Show all measures</button>
        </div>
        : <EmptyState title="No numeric measures found" description="This dataset did not contain numeric fields to summarize." />}
    </section>
    <section className="dashboard-section" aria-labelledby="visuals-title">
      <div className="section-heading"><div><p className="eyebrow">TRENDS &amp; BREAKDOWNS</p><h2 id="visuals-title">Visual analysis</h2>
        <p className="section-description">Charts use computed values from the uploaded dataset. No illustrative or sample data is shown.</p></div>
        {displayAnalysis.charts.length > 0 && <div className="visual-tools">
          <label className="chart-palette-control" htmlFor="global-chart-palette"><span>Global palette</span>
            <select id="global-chart-palette" value={chartPalette} onChange={(event) => {
              const nextPalette = chartPaletteOptions.find((option) => option.id === event.currentTarget.value);
              if (nextPalette) setChartPalette(nextPalette.id);
            }}>
              {chartPaletteOptions.map((option) => <option value={option.id} key={option.id}>{option.label}</option>)}
            </select>
          </label>
          <details className="visual-manager"><summary>More visuals ({shownVisualCount} of {displayAnalysis.charts.length} shown)</summary>
            <div className="visual-manager-list">{displayAnalysis.charts.map((chart) => <label key={chart.id}>
              <input type="checkbox" checked={!hiddenChartIds.includes(chart.id)} onChange={(event) => toggleChartVisibility(chart.id, event.target.checked)} />
              <span>{formatChartTitle(chart.title)}</span>
            </label>)}</div>
          </details>
        </div>}</div>
      {visibleCharts.length > 20 && <p className="filter-scope-note">The report supports up to 20 visible visuals. Hide extras to include the rest.</p>}
      {displayAnalysis.row_count === 0 ? <EmptyState title="No rows match these filters" description="Clear or adjust the selected filters to see dashboard results." />
        : displayAnalysis.charts.length > 0 && visibleCharts.length > 0
          ? <div className="chart-grid">{visibleCharts.map((chart, index) => <ChartCard
            chart={chart} key={chart.id} isVisible={isVisible} displayType={displayTypes[chart.id] ?? chart.display_type ?? chart.type}
            globalPalette={chartPalette} themePalette={themeChartPalette} colorSettings={chartColorSettings[chart.id] ?? {}}
            onColorSettingsChange={(settings) => setChartColorSettings((current) => ({ ...current, [chart.id]: settings }))}
            onResetColorSettings={() => resetChartColorSettings(chart.id)}
            wide={wideChartIds.includes(chart.id)}
            orderIndex={index} totalVisible={visibleCharts.length}
            onChangeType={(type) => setDisplayTypes((current) => ({ ...current, [chart.id]: type }))}
            onMove={(direction) => moveChart(chart.id, direction)} onToggleWide={() => toggleChartWidth(chart.id)}
            onHide={() => toggleChartVisibility(chart.id, false)} />)}</div>
          : displayAnalysis.charts.length > 0 ? <EmptyState title="All visuals are hidden" description="Use More visuals above to show one or more charts." />
            : <EmptyState title="No charts available" description="There were not enough relevant values to create a chart for this dataset." />}
    </section>
    <section className="dashboard-section" aria-labelledby="insights-title">
      <div className="section-heading insights-heading">
        <div><p className="eyebrow">AI-ASSISTED, EVIDENCE-LED</p><h2 id="insights-title">Insights for your question</h2></div>
        <span className="ai-badge">{activeFilterCount ? "Filtered view" : "Full analysis"} · Gemini</span>
      </div>
      <div className="insight-scope-bar" role="status">
        <span className="insight-scope-dot" aria-hidden="true" />
        <div><strong>{activeFilterCount ? "Generated scope" : "Analysis scope"}</strong>
          <small>{activeFilterCount ? `${displayAnalysis.row_count.toLocaleString()} of ${analysis.row_count.toLocaleString()} rows · ${activeFilterCount} active filter${activeFilterCount === 1 ? "" : "s"}` : `${analysis.row_count.toLocaleString()} analyzed rows`}</small></div>
      </div>
      {displayAnalysis.row_count === 0 ? <div className="ai-empty-state"><strong>No evidence is available for this view</strong>
        <p>Clear or adjust the active filters to restore rows before generating insights.</p>
        <button className="button button-secondary" type="button" onClick={clearFilters}>Clear filters</button></div>
        : isGeneratingInsights ? <div className="loading-card" role="status"><span className="spinner spinner-dark" aria-hidden="true" />
          <div><strong>Preparing insights for this view</strong><small>Computed measures and charts remain available while Gemini responds.</small></div></div>
        : insightsError ? <div className="ai-error"><div><strong>AI insights are unavailable</strong><p>{insightsError}</p><small>Computed measures and charts remain available.</small></div>
          <button className="button button-secondary" type="button" onClick={() => onRetryInsights(activeFilters)} disabled={isGeneratingInsights}>Try again</button></div>
        : insights ? <div className="insights-content"><article className="executive-summary"><span className="summary-label">EXECUTIVE SUMMARY</span>
          <p>{insights.executive_summary}</p></article>
          {metrics.length > 0 && <details className="insight-evidence">
            <summary>Computed evidence for this view ({metrics.length} measures)</summary>
            <p>These aggregates match the current dashboard scope and provide context for the AI insights.</p>
            <dl>{metrics.map(([name, stats]) => <div key={name}>
              <dt>{formatColumnLabel(name)}</dt>
              <dd><span>{stats.aggregation.toUpperCase()}</span><strong>{formatMetricValue(name, stats.aggregate_value)}</strong>
                <small>{formatNumber(stats.count)} values</small></dd>
            </div>)}</dl>
          </details>}
          <div className="insight-grid">
            <InsightList title="Key observations" tone="observation" items={insights.insights} />
            <InsightList title="Opportunities" tone="opportunity" items={insights.opportunities} />
            <InsightList title="Risks to watch" tone="risk" items={insights.risks} />
            <InsightList title="Recommended next steps" tone="recommendation" items={insights.recommendations} />
          </div></div>
        : <div className="ai-empty-state"><strong>Insights have not been generated</strong>
          <p>Generate evidence-based observations for the current dashboard scope.</p>
          <button className="button button-primary" type="button" onClick={() => onRetryInsights(activeFilters)} disabled={isGeneratingInsights}>Generate insights</button></div>}
    </section>

    <section className="dashboard-section chat-section" aria-labelledby="chat-title">
      <div className="section-heading"><div><p className="eyebrow">FOLLOW-UP</p><h2 id="chat-title">Ask about these results</h2>
        <p className="section-description">{activeFilterCount ? "Responses use the active filter scope and computed aggregates, not raw spreadsheet rows." : "Responses use the full analysis and computed aggregates, not raw spreadsheet rows."}</p></div></div>
      <div className="chat-card">
        <div className="chat-context-bar">
          <span className="chat-context-icon" aria-hidden="true">i</span>
          <div><strong>{activeFilterCount ? "Filtered evidence" : "Full-analysis evidence"}</strong>
            <span>{activeFilterCount ? `${displayAnalysis.row_count.toLocaleString()} of ${analysis.row_count.toLocaleString()} rows · ${activeFilterCount} active filter${activeFilterCount === 1 ? "" : "s"}` : `${analysis.row_count.toLocaleString()} analyzed rows`}</span></div>
        </div>
        {messages.length === 0 && displayAnalysis.row_count > 0 && <div className="chat-suggestions" aria-label="Suggested questions">
          {[
            metrics[0] ? `What stands out about ${metrics[0][0]}?` : "What is the strongest finding?",
            displayAnalysis.time_series[0] ? `How does ${displayAnalysis.time_series[0].metric} change over time?` : "Which segment should I investigate?",
          ].map((suggestion) => <button type="button" className="chat-suggestion" key={suggestion}
            onClick={() => onQuestionChange(suggestion)} disabled={isAsking}>{suggestion}</button>)}
        </div>}
        {messages.length === 0 ? <p className="chat-empty">Ask about a measure, time trend, or segment shown in this analysis.</p>
          : <div className="chat-messages" aria-live="polite">{messages.map((message, index) =>
            <article className={`chat-message chat-${message.role}`} aria-label={message.role === "assistant" ? "Assistant response" : "Your question"} key={`${message.role}-${index}`}>
              <span className="chat-avatar" aria-hidden="true">{message.role === "assistant" ? "M" : "You"}</span><p>{message.content}</p>
            </article>)}</div>}
        {chatError && <ErrorNotice message={chatError} />}
        {displayAnalysis.row_count === 0 ? <div className="chat-no-rows" role="status">Clear the active filters to ask about this view.</div> : <form className="chat-form" onSubmit={(event) => onSubmitQuestion(event, activeFilters)}>
          <label className="visually-hidden" htmlFor="chat-question">Ask a question about this analysis</label>
          <input id="chat-question" type="text" value={question} onChange={(event) => onQuestionChange(event.target.value)}
            placeholder="e.g. Which region had the highest total profit?" maxLength={500} disabled={isAsking} />
          <button className="button button-primary chat-send" type="submit" disabled={isAsking || question.trim().length < 2}>
            {isAsking ? <><span className="spinner" aria-hidden="true" /> Asking...</> : <>Ask <span aria-hidden="true">&uarr;</span></>}</button>
        </form>}
        {isAsking && <p className="chat-status" role="status">Checking the computed evidence...</p>}
      </div>
    </section>
    <section className="dashboard-section worksheet-section" id="worksheet-section" aria-labelledby="worksheet-title">
      <div className="section-heading"><div><p className="eyebrow">SOURCE DATA</p><h2 id="worksheet-title">Worksheet</h2>
        <p className="section-description">View the uploaded sheet in pages. Dates are formatted for readability; source values remain unchanged.</p></div></div>
      <DatasetViewer analysisId={upload.analysis_id} rowCount={upload.profile.row_count} dateColumns={upload.profile.date_columns} />
    </section>
    </div>
  </div>;
}

function filtersMatch(left: DashboardFilters, right: DashboardFilters): boolean {
  const normalize = (filters: DashboardFilters) => ({
    date_ranges: Object.entries(filters.date_ranges)
      .filter(([, range]) => range.start || range.end)
      .sort(([leftColumn], [rightColumn]) => leftColumn.localeCompare(rightColumn))
      .map(([column, range]) => [column, range.start ?? "", range.end ?? ""]),
    categories: Object.entries(filters.categories)
      .filter(([, values]) => values.length > 0)
      .sort(([leftColumn], [rightColumn]) => leftColumn.localeCompare(rightColumn))
      .map(([column, values]) => [column, [...values].sort()]),
  });
  return JSON.stringify(normalize(left)) === JSON.stringify(normalize(right));
}

function KpiCard({
  label, value, note, explanation, formula,
}: {
  label: string; value: string; note: string; explanation: string; formula: string;
}) {
  return <article className="kpi-card"><span>{label}</span><strong>{value}</strong><small>{note}</small>
    <CalculationHelp explanation={explanation} formula={formula} />
  </article>;
}

function CalculationHelp({ explanation, formula }: { explanation: string; formula: string }) {
  return <details className="calculation-help">
    <summary aria-label="How this value is calculated" title="How this value is calculated"><span aria-hidden="true">i</span></summary>
    <div><p>{explanation}</p><code>{formula}</code></div>
  </details>;
}

function getChartMetricName(chart: Chart): string {
  const distribution = /^Distribution of (.+)$/i.exec(chart.title);
  if (distribution) return distribution[1];
  const byIndex = chart.title.lastIndexOf(" by ");
  const titlePrefix = byIndex < 0 ? chart.title : chart.title.slice(0, byIndex);
  return titlePrefix.replace(/^(?:Total|Average|Count)\s+/i, "").trim();
}

function ChartCard({
  chart, isVisible, displayType, wide, orderIndex, totalVisible, globalPalette, themePalette, colorSettings,
  onChangeType, onMove, onToggleWide, onHide, onColorSettingsChange, onResetColorSettings,
}: {
  chart: Chart; isVisible: boolean; displayType: ChartDisplayType; wide: boolean; orderIndex: number; totalVisible: number;
  globalPalette: ChartPaletteId; themePalette: string[]; colorSettings: ChartColorSettings;
  onChangeType: (type: ChartDisplayType) => void; onMove: (direction: -1 | 1) => void; onToggleWide: () => void; onHide: () => void;
  onColorSettingsChange: (settings: ChartColorSettings) => void; onResetColorSettings: () => void;
}) {
  const valueLabel = chart.aggregation === "mean" ? "Average" : chart.aggregation === "count" ? "Count" : "Total";
  const axisName = chart.x_key === "period" ? "period" : chart.x_key === "category" ? "category" : "value range";
  const metricName = getChartMetricName(chart);
  const chartTitle = formatChartTitle(chart.title);
  const chartTypes = getAvailableChartTypes(chart);
  const selectedType = chartTypes.includes(displayType) ? displayType : chart.type;
  const xLabel = chart.x_key === "period" ? "Period" : chart.x_key === "range" ? "Value range" : "Category";
  const activePalette = colorSettings.palette ?? globalPalette;
  const colors = getChartPaletteColors(activePalette, themePalette);
  const seriesColor = colorSettings.seriesColor ?? colors[0];
  const renderedSeriesColor = colorSettings.seriesColor
    ?? (activePalette === "theme" ? "var(--chart-segment-1)" : colors[0]);
  const usesCategoryColors = selectedType === "pie" || selectedType === "donut";
  const categoryColor = (point: Chart["data"][number], index: number, forPicker = false) => {
    const category = String(point[chart.x_key] ?? "");
    const override = colorSettings.categoryColors?.[category];
    if (override) return override;
    if (activePalette === "theme" && !forPicker) return `var(--chart-segment-${(index % 6) + 1})`;
    return colors[index % colors.length];
  };
  function changePalette(value: string) {
    if (value === "global") {
      onColorSettingsChange({});
      return;
    }
    const palette = chartPaletteOptions.find((option) => option.id === value);
    if (palette) onColorSettingsChange({ palette: palette.id });
  }
  function changeSeriesColor(color: string) {
    onColorSettingsChange({ ...colorSettings, seriesColor: color });
  }
  function changeCategoryColor(category: string, color: string) {
    onColorSettingsChange({
      ...colorSettings,
      categoryColors: { ...colorSettings.categoryColors, [category]: color },
    });
  }
  const tooltipProps = {
    formatter: (value: unknown): [string, string] =>
      [formatMetricValue(metricName, Number(value ?? 0)), `${valueLabel} · ${formatColumnLabel(metricName)}`],
    labelFormatter: (label: unknown): string => chart.x_key === "period" ? formatMonthLabel(label) : String(label),
    contentStyle: { backgroundColor: "var(--surface)", borderColor: "var(--border)", borderRadius: 8, color: "var(--text)" },
    labelStyle: { color: "var(--text-muted)" },
  };
  return <article className={`chart-card ${wide ? "chart-card-wide" : ""}`}>
    <div className="chart-card-top">
      <div className="chart-card-heading"><div><h3>{chartTitle}</h3><p>{valueLabel} {formatColumnLabel(metricName)} by {axisName}</p></div></div>
      <div className="chart-card-options">
        <label><span>Visual type</span><select value={selectedType} onChange={(event) => {
          const selectedType = chartTypes.find((type) => type === event.currentTarget.value);
          if (selectedType) onChangeType(selectedType);
        }}>
          {chartTypes.map((type) => <option value={type} key={type}>{chartTypeLabel(type)}</option>)}
        </select></label>
        <button className="button button-quiet" type="button" onClick={onHide}>Hide</button>
      </div>
    </div>
    <div className="tile-controls" role="group" aria-label={`Layout controls for ${chartTitle}`}>
      <button className="button button-quiet" type="button" onClick={() => onMove(-1)} disabled={orderIndex === 0} aria-label={`Move ${chartTitle} earlier`}>Move up</button>
      <button className="button button-quiet" type="button" onClick={() => onMove(1)} disabled={orderIndex === totalVisible - 1} aria-label={`Move ${chartTitle} later`}>Move down</button>
      <button className="button button-quiet" type="button" onClick={onToggleWide} aria-pressed={wide}>
        {wide ? "Use half width" : "Use full width"}
      </button>
    </div>
    <details className="chart-color-settings">
      <summary>Customize colors</summary>
      <div className="chart-color-options">
        <label><span>Palette</span><select value={colorSettings.palette ?? "global"} onChange={(event) => changePalette(event.currentTarget.value)}>
          <option value="global">Global ({chartPaletteLabels[globalPalette]})</option>
          {chartPaletteOptions.map((option) => <option value={option.id} key={option.id}>{option.label}</option>)}
        </select></label>
        {usesCategoryColors
          ? <div className="chart-category-colors" role="group" aria-label={`${chartTitle} category colors`}>
            {chart.data.map((point, index) => {
              const category = String(point[chart.x_key] ?? "");
              return <label key={`${category}-${index}`}><span>{category || "(empty)"}</span>
                <input type="color" value={categoryColor(point, index, true)} aria-label={`Color for ${category || "empty category"}`}
                  onChange={(event) => changeCategoryColor(category, event.currentTarget.value)} />
              </label>;
            })}
          </div>
          : <label><span>Series color</span><input type="color" value={seriesColor} aria-label={`Series color for ${chartTitle}`}
            onChange={(event) => changeSeriesColor(event.currentTarget.value)} /></label>}
        <button className="button button-secondary chart-color-reset" type="button" onClick={onResetColorSettings}
          disabled={!colorSettings.palette && !colorSettings.seriesColor && !colorSettings.categoryColors}>
          Reset to palette
        </button>
      </div>
    </details>
    {isVisible && (selectedType === "table" ? <ChartValuesTable chart={chart} xLabel={xLabel} valueLabel={valueLabel} />
      : <div className="chart-container" role="img" aria-label={`${chartTitle}, ${selectedType} chart with ${valueLabel.toLowerCase()} values`}>
      <ResponsiveContainer width="100%" height="100%">
        {selectedType === "line" ? <LineChart data={chart.data} margin={{ top: 14, right: 18, bottom: 4, left: 4 }}>
          <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--chart-grid)" />
          <XAxis dataKey={chart.x_key} tickLine={false} axisLine={false} tick={{ fill: "var(--chart-axis)", fontSize: 11 }} minTickGap={24}
            tickFormatter={chart.x_key === "period" ? formatMonthLabel : undefined} />
          <YAxis tickLine={false} axisLine={false} tick={{ fill: "var(--chart-axis)", fontSize: 11 }} tickFormatter={(value) => formatCompactMetric(metricName, value)} width={64} />
          <Tooltip {...tooltipProps} /><Line type="monotone" dataKey="value" stroke={renderedSeriesColor} strokeWidth={2.5} dot={{ r: 3, fill: renderedSeriesColor }} activeDot={{ r: 5, fill: renderedSeriesColor }} />
        </LineChart> : selectedType === "area" ? <AreaChart data={chart.data} margin={{ top: 14, right: 18, bottom: 4, left: 4 }}>
          <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--chart-grid)" />
          <XAxis dataKey={chart.x_key} tickLine={false} axisLine={false} tick={{ fill: "var(--chart-axis)", fontSize: 11 }} minTickGap={24}
            tickFormatter={chart.x_key === "period" ? formatMonthLabel : undefined} />
          <YAxis tickLine={false} axisLine={false} tick={{ fill: "var(--chart-axis)", fontSize: 11 }} tickFormatter={(value) => formatCompactMetric(metricName, value)} width={64} />
          <Tooltip {...tooltipProps} /><Area type="monotone" dataKey="value" stroke={renderedSeriesColor} fill={renderedSeriesColor} fillOpacity={0.2} />
        </AreaChart> : selectedType === "pie" || selectedType === "donut" ? <PieChart>
          <Tooltip {...tooltipProps} /><Legend />
          <Pie data={chart.data} dataKey="value" nameKey={chart.x_key} innerRadius={selectedType === "donut" ? "55%" : 0}
            outerRadius="78%" paddingAngle={selectedType === "donut" ? 2 : 0} label={chart.data.length <= 6}>
            {chart.data.map((point, index) => <Cell key={`${String(point[chart.x_key])}-${index}`} fill={categoryColor(point, index)} />)}
          </Pie>
        </PieChart> : <BarChart data={chart.data} margin={{ top: 14, right: 18, bottom: 22, left: 4 }}>
          <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--chart-grid)" />
          <XAxis dataKey={chart.x_key} tickLine={false} axisLine={false} tick={{ fill: "var(--chart-axis)", fontSize: 11 }}
            interval="preserveStartEnd" minTickGap={16} angle={chart.x_key === "category" ? -12 : 0}
            textAnchor={chart.x_key === "category" ? "end" : "middle"} height={chart.x_key === "category" ? 46 : 28}
            tickFormatter={chart.x_key === "period" ? formatMonthLabel : undefined} />
          <YAxis tickLine={false} axisLine={false} tick={{ fill: "var(--chart-axis)", fontSize: 11 }} tickFormatter={(value) => formatCompactMetric(metricName, value)} width={64} />
          <Tooltip {...tooltipProps} /><Bar dataKey="value" fill={renderedSeriesColor} radius={[4, 4, 0, 0]} maxBarSize={42} />
        </BarChart>}
      </ResponsiveContainer>
    </div>)}
    {chart.methodology && <details className="calculation-help chart-methodology">
      <summary>Calculation</summary>
      <div><p>{chart.methodology.explanation}</p><code>{chart.methodology.formula}</code></div>
    </details>}
    {isVisible && selectedType !== "table" && <details className="chart-data"><summary>View chart values</summary><ChartValuesTable chart={chart} xLabel={xLabel} valueLabel={valueLabel} /></details>}
  </article>;
}

function getAvailableChartTypes(chart: Chart): ChartDisplayType[] {
  const types: ChartDisplayType[] = ["bar"];
  if (chart.x_key === "period") types.push("line", "area");
  const positiveCategoryValues = chart.data.some((point) => Number(point.value) > 0);
  if (chart.x_key === "category" && positiveCategoryValues && chart.data.every((point) => Number(point.value) >= 0)) {
    types.push("pie", "donut");
  }
  types.push("table");
  return types;
}

function chartTypeLabel(type: ChartDisplayType): string {
  const labels: Record<ChartDisplayType, string> = {
    bar: "Bar / column",
    line: "Line",
    area: "Area",
    pie: "Pie",
    donut: "Donut",
    table: "Table",
  };
  return labels[type];
}

function ChartValuesTable({ chart, xLabel, valueLabel }: { chart: Chart; xLabel: string; valueLabel: string }) {
  const metricName = getChartMetricName(chart);
  return <div className="table-scroll"><table>
    <caption className="visually-hidden">Values for {formatChartTitle(chart.title)}</caption>
    <thead><tr><th scope="col">{xLabel}</th><th scope="col">{valueLabel} ({formatColumnLabel(metricName)})</th></tr></thead>
    <tbody>{chart.data.map((point, index) => <tr key={index}>
      <td>{chart.x_key === "period" ? formatMonthLabel(point[chart.x_key]) : String(point[chart.x_key] ?? "")}</td>
      <td>{formatMetricValue(metricName, Number(point.value ?? 0))}</td>
    </tr>)}</tbody>
  </table></div>;
}

function formatMonthLabel(value: unknown): string {
  const text = String(value ?? "");
  const match = /^(\d{4})-(\d{2})(?:-\d{2})?$/.exec(text);
  if (!match) return text;
  const year = Number(match[1]);
  const month = Number(match[2]);
  if (month < 1 || month > 12) return text;
  const day = text.length > 7 ? Number(text.slice(8, 10)) : undefined;
  return new Intl.DateTimeFormat(undefined, {
    month: "long",
    year: day === undefined ? "numeric" : undefined,
    day: day === undefined ? undefined : "numeric",
  }).format(new Date(year, month - 1, day ?? 1));
}

function InsightList({ title, tone, items }: { title: string; tone: "observation" | "opportunity" | "risk" | "recommendation"; items: string[] }) {
  return <article className={`insight-card insight-card-${tone}`}>
    <div className="insight-card-heading"><span aria-hidden="true" /><h3>{title}</h3></div>
    {items.length ? <ul>{items.map((item, index) => <li key={`${title}-${index}`}>{item}</li>)}</ul> : <p className="empty-list">No additional points identified.</p>}
  </article>;
}

function EmptyState({ title, description }: { title: string; description: string }) {
  return <div className="empty-state"><h3>{title}</h3><p>{description}</p></div>;
}
