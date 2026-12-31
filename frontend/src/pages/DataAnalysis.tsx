import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import {
  BarChart3,
  FileSpreadsheet,
  Loader2,
  Sparkles,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { useAuth } from "../contexts/AuthContext";
import { usePreferences } from "../contexts/PreferencesContext";
import { useToast } from "../contexts/ToastContext";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import {
  deleteDatasetApi,
  fetchAnalyticsStatus,
  fetchDatasetAnalysisApi,
  fetchDatasetChartApi,
  fetchDatasetInsightsApi,
  fetchDatasetsApi,
  uploadDatasetApi,
} from "../services/api";
import type {
  AnalyticsStatusResponse,
  ChartDataResponse,
  ChartType,
  DatasetAnalysisResponse,
  DatasetInsightsResponse,
  DatasetItemResponse,
} from "../types/api";
import { formatFileSize, validateSelectedFiles } from "../utils/files";
import { DatasetChart } from "../components/charts/DatasetChart";
import { ModuleHeader } from "../components/common/ModuleHeader";
import {
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  StatusBanner,
} from "../components/common/StateViews";

const DATA_EXTENSIONS = [".csv", ".xlsx", ".xls"];
const CHART_OPTIONS: Array<{ value: ChartType; label: string }> = [
  { value: "bar", label: "Bar Chart" },
  { value: "line", label: "Line Chart" },
  { value: "pie", label: "Pie Chart" },
  { value: "histogram", label: "Histogram" },
  { value: "scatter", label: "Scatter Plot" },
  { value: "heatmap", label: "Correlation Heatmap" },
];

export default function DataAnalysis() {
  useDocumentTitle("Data Analysis");
  const fileInputRef = useRef<HTMLInputElement>(null);
  const { accessToken } = useAuth();
  const { language } = usePreferences();
  const { pushToast } = useToast();

  const [status, setStatus] = useState<AnalyticsStatusResponse | null>(null);
  const [datasets, setDatasets] = useState<DatasetItemResponse[]>([]);
  const [analysis, setAnalysis] = useState<DatasetAnalysisResponse | null>(null);
  const [chartType, setChartType] = useState<ChartType>("bar");
  const [xColumn, setXColumn] = useState("");
  const [yColumn, setYColumn] = useState("");
  const [aggregation, setAggregation] = useState<"mean" | "sum" | "median">("mean");
  const [bins, setBins] = useState(10);
  const [chart, setChart] = useState<ChartDataResponse | null>(null);
  const [insights, setInsights] = useState<DatasetInsightsResponse | null>(null);
  const [insightQuestion, setInsightQuestion] = useState("");

  const [loadingList, setLoadingList] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [loadingAnalysis, setLoadingAnalysis] = useState(false);
  const [loadingChart, setLoadingChart] = useState(false);
  const [loadingInsights, setLoadingInsights] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [chartError, setChartError] = useState<string | null>(null);

  const loadDatasets = useCallback(async () => {
    if (!accessToken) return;
    setLoadingList(true);
    try {
      const list = await fetchDatasetsApi(accessToken);
      setDatasets(list);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load datasets.");
    } finally {
      setLoadingList(false);
    }
  }, [accessToken]);

  useEffect(() => {
    fetchAnalyticsStatus()
      .then(setStatus)
      .catch(() => setStatus(null));
    void loadDatasets();
  }, [loadDatasets]);

  const applyDefaultColumns = (data: DatasetAnalysisResponse) => {
    const firstCol = data.columns[0]?.name ?? "";
    const numCols = data.columns.filter((c) => c.kind === "numeric").map((c) => c.name);
    const catCols = data.columns.filter((c) => c.kind !== "numeric").map((c) => c.name);
    setXColumn(catCols[0] ?? numCols[0] ?? firstCol);
    setYColumn(numCols[0] ?? "");
    setChart(null);
    setChartError(null);
    setInsights(null);
  };

  const handleUpload = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0 || !accessToken) return;
    const { accepted, rejected } = validateSelectedFiles(fileList, DATA_EXTENSIONS);
    if (rejected.length > 0) {
      pushToast({
        title: "Invalid dataset file",
        description: rejected.map((r) => `${r.name}: ${r.reason}`).join(" "),
        variant: "error",
      });
      return;
    }

    setUploading(true);
    setError(null);
    try {
      const result = await uploadDatasetApi(accessToken, accepted[0].file);
      setAnalysis(result);
      applyDefaultColumns(result);
      setDatasets((prev) => [result.dataset, ...prev.filter((d) => d.id !== result.dataset.id)]);
      pushToast({
        title: "Dataset analyzed",
        description: `${result.row_count.toLocaleString()} rows × ${result.column_count} columns processed.`,
        variant: "success",
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to upload and parse dataset.");
    } finally {
      setUploading(false);
    }
  };

  const handleSelectDataset = async (datasetId: string) => {
    if (!accessToken) return;
    setLoadingAnalysis(true);
    setError(null);
    try {
      const result = await fetchDatasetAnalysisApi(accessToken, datasetId);
      setAnalysis(result);
      applyDefaultColumns(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to analyze dataset.");
    } finally {
      setLoadingAnalysis(false);
    }
  };

  const handleDeleteDataset = async (datasetId: string) => {
    if (!accessToken) return;
    try {
      await deleteDatasetApi(accessToken, datasetId);
      setDatasets((prev) => prev.filter((d) => d.id !== datasetId));
      if (analysis?.dataset.id === datasetId) {
        setAnalysis(null);
        setChart(null);
        setInsights(null);
      }
      pushToast({ title: "Dataset deleted", variant: "info" });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete dataset.");
    }
  };

  const handleGenerateChart = async (event?: FormEvent) => {
    event?.preventDefault();
    if (!accessToken || !analysis) return;
    setLoadingChart(true);
    setChartError(null);
    try {
      const res = await fetchDatasetChartApi(accessToken, analysis.dataset.id, {
        chart_type: chartType,
        x_column: chartType === "heatmap" ? null : xColumn || null,
        y_column:
          chartType === "heatmap" || chartType === "histogram" ? null : yColumn || null,
        aggregation,
        bins,
      });
      setChart(res);
    } catch (err) {
      setChart(null);
      setChartError(err instanceof Error ? err.message : "Unable to generate chart.");
    } finally {
      setLoadingChart(false);
    }
  };

  const handleGenerateInsights = async () => {
    if (!accessToken || !analysis) return;
    setLoadingInsights(true);
    setError(null);
    try {
      const res = await fetchDatasetInsightsApi(accessToken, analysis.dataset.id, {
        question: insightQuestion.trim() || null,
        language,
      });
      setInsights(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to generate dataset insights.");
    } finally {
      setLoadingInsights(false);
    }
  };

  return (
    <div className="space-y-6 pb-8">
      <ModuleHeader
        icon={BarChart3}
        title="Data Analysis"
        teluguTitle="డేటా విశ్లేషణ"
        badge="Pandas · NumPy · Recharts"
        subtitle="Upload CSV, XLSX, or XLS files for real statistical profiling, data-quality checks, interactive visualizations, and optional AI explanations."
      />

      {/* Upload Section */}
      <section className="rounded-2xl border-2 border-dashed border-surface-border bg-surface-card p-6 text-center">
        <input
          ref={fileInputRef}
          type="file"
          accept={DATA_EXTENSIONS.join(",")}
          className="sr-only"
          onChange={(e) => {
            void handleUpload(e.target.files);
            e.target.value = "";
          }}
        />
        <FileSpreadsheet className="mx-auto h-9 w-9 text-brand-primary" aria-hidden="true" />
        <h2 className="mt-3 text-sm font-semibold text-ink-primary">Upload CSV or Excel dataset</h2>
        <p className="mt-1 text-xs text-ink-secondary">
          Formats: .csv, .xlsx, .xls · Max {status?.max_upload_size_mb ?? 20} MB · Up to{" "}
          {(status?.max_rows ?? 50000).toLocaleString()} rows · Formulas are never executed
        </p>
        <button
          type="button"
          disabled={uploading}
          onClick={() => fileInputRef.current?.click()}
          className="mt-4 inline-flex items-center gap-2 rounded-xl bg-brand-primary px-4 py-2.5 text-sm font-semibold text-white hover:bg-brand-hover disabled:opacity-50"
        >
          {uploading ? (
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
          ) : (
            <UploadCloud className="h-4 w-4" aria-hidden="true" />
          )}
          {uploading ? "Uploading & Analyzing…" : "Upload Dataset"}
        </button>
      </section>

      {error && <ErrorState title="Dataset error" message={error} />}

      {/* User Datasets List */}
      <section className="space-y-3">
        <h2 className="text-sm font-semibold text-ink-primary">
          Your Uploaded Datasets ({datasets.length})
        </h2>
        {loadingList ? (
          <LoadingSkeleton lines={2} />
        ) : datasets.length === 0 ? (
          <EmptyState
            icon={BarChart3}
            title="No datasets uploaded yet"
            description="Upload a CSV, XLSX, or XLS file above to compute descriptive statistics, missing values, duplicates, correlations, and charts."
          />
        ) : (
          <ul className="divide-y divide-surface-border rounded-2xl border border-surface-border bg-surface-card shadow-sm">
            {datasets.map((item) => {
              const isSelected = analysis?.dataset.id === item.id;
              return (
                <li
                  key={item.id}
                  className={`flex items-center justify-between gap-3 px-4 py-3 ${
                    isSelected ? "bg-brand-soft/60" : ""
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => void handleSelectDataset(item.id)}
                    className="min-w-0 flex-1 text-left"
                  >
                    <p className="truncate text-sm font-medium text-ink-primary">{item.filename}</p>
                    <p className="text-xs text-ink-secondary">
                      {item.extension.toUpperCase()} · {formatFileSize(item.size_bytes)} ·{" "}
                      {new Date(item.created_at).toLocaleString()}
                    </p>
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDeleteDataset(item.id)}
                    aria-label={`Delete dataset ${item.filename}`}
                    className="rounded-lg p-2 text-ink-secondary hover:bg-surface-subtle hover:text-red-600"
                  >
                    <Trash2 className="h-4 w-4" aria-hidden="true" />
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      {loadingAnalysis && <LoadingSkeleton lines={6} />}

      {analysis && !loadingAnalysis && (
        <div className="space-y-6">
          {/* Summary KPI Cards */}
          <section className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-xl border border-surface-border bg-surface-card p-4 shadow-sm">
              <p className="text-xs text-ink-secondary">Rows</p>
              <p className="mt-1 text-2xl font-bold text-ink-primary">
                {analysis.row_count.toLocaleString()}
              </p>
            </div>
            <div className="rounded-xl border border-surface-border bg-surface-card p-4 shadow-sm">
              <p className="text-xs text-ink-secondary">Columns</p>
              <p className="mt-1 text-2xl font-bold text-ink-primary">{analysis.column_count}</p>
            </div>
            <div className="rounded-xl border border-surface-border bg-surface-card p-4 shadow-sm">
              <p className="text-xs text-ink-secondary">Missing Values</p>
              <p className="mt-1 text-2xl font-bold text-ink-primary">
                {analysis.missing_values.missing_percent}%
              </p>
              <p className="text-[11px] text-ink-secondary">
                {analysis.missing_values.total_missing.toLocaleString()} cells
              </p>
            </div>
            <div className="rounded-xl border border-surface-border bg-surface-card p-4 shadow-sm">
              <p className="text-xs text-ink-secondary">Duplicate Rows</p>
              <p className="mt-1 text-2xl font-bold text-ink-primary">
                {analysis.duplicates.duplicate_row_count.toLocaleString()}
              </p>
              <p className="text-[11px] text-ink-secondary">
                {analysis.duplicates.duplicate_percent}%
              </p>
            </div>
          </section>

          {/* Interactive Recharts Builder */}
          <section className="space-y-4 rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm">
            <h2 className="text-base font-semibold text-ink-primary">Interactive Visualizations</h2>
            <form onSubmit={handleGenerateChart} className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
              <div>
                <label htmlFor="chart-type" className="block text-xs font-medium text-ink-secondary">
                  Chart Type
                </label>
                <select
                  id="chart-type"
                  value={chartType}
                  onChange={(e) => setChartType(e.target.value as ChartType)}
                  className="mt-1 h-10 w-full rounded-lg border border-surface-border bg-surface-bg px-3 text-sm text-ink-primary"
                >
                  {CHART_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>

              {chartType !== "heatmap" && (
                <div>
                  <label htmlFor="chart-x" className="block text-xs font-medium text-ink-secondary">
                    X / Primary Column
                  </label>
                  <select
                    id="chart-x"
                    value={xColumn}
                    onChange={(e) => setXColumn(e.target.value)}
                    className="mt-1 h-10 w-full rounded-lg border border-surface-border bg-surface-bg px-3 text-sm text-ink-primary"
                  >
                    {analysis.columns.map((c) => (
                      <option key={c.name} value={c.name}>
                        {c.name} ({c.kind})
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {chartType !== "heatmap" && chartType !== "histogram" && (
                <div>
                  <label htmlFor="chart-y" className="block text-xs font-medium text-ink-secondary">
                    Y / Value Column
                  </label>
                  <select
                    id="chart-y"
                    value={yColumn}
                    onChange={(e) => setYColumn(e.target.value)}
                    className="mt-1 h-10 w-full rounded-lg border border-surface-border bg-surface-bg px-3 text-sm text-ink-primary"
                  >
                    <option value="">
                      {chartType === "bar" || chartType === "pie" ? "Row count (default)" : "Select numeric…"}
                    </option>
                    {analysis.columns
                      .filter((c) => c.kind === "numeric")
                      .map((c) => (
                        <option key={c.name} value={c.name}>
                          {c.name}
                        </option>
                      ))}
                  </select>
                </div>
              )}

              {chartType === "bar" && yColumn && (
                <div>
                  <label htmlFor="chart-agg" className="block text-xs font-medium text-ink-secondary">
                    Aggregation
                  </label>
                  <select
                    id="chart-agg"
                    value={aggregation}
                    onChange={(e) => setAggregation(e.target.value as "mean" | "sum" | "median")}
                    className="mt-1 h-10 w-full rounded-lg border border-surface-border bg-surface-bg px-3 text-sm text-ink-primary"
                  >
                    <option value="mean">Mean</option>
                    <option value="sum">Sum</option>
                    <option value="median">Median</option>
                  </select>
                </div>
              )}

              {chartType === "histogram" && (
                <div>
                  <label htmlFor="chart-bins" className="block text-xs font-medium text-ink-secondary">
                    Bins
                  </label>
                  <input
                    id="chart-bins"
                    type="number"
                    min={3}
                    max={40}
                    value={bins}
                    onChange={(e) => setBins(Number(e.target.value) || 10)}
                    className="mt-1 h-10 w-full rounded-lg border border-surface-border bg-surface-bg px-3 text-sm text-ink-primary"
                  />
                </div>
              )}

              <div className="flex items-end">
                <button
                  type="submit"
                  disabled={loadingChart}
                  className="inline-flex h-10 w-full items-center justify-center gap-2 rounded-xl bg-brand-primary px-4 text-sm font-semibold text-white hover:bg-brand-hover disabled:opacity-50"
                >
                  {loadingChart && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
                  Plot Chart
                </button>
              </div>
            </form>

            {chartError && <ErrorState title="Chart error" message={chartError} />}
            {chart && <DatasetChart chart={chart} />}
          </section>

          {/* Optional AI Insights */}
          <section className="space-y-4 rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="flex items-center gap-2 text-base font-semibold text-ink-primary">
                <Sparkles className="h-4 w-4 text-brand-primary" aria-hidden="true" />
                Optional AI Dataset Explanation
              </h2>
              {status && !status.ai_configured && (
                <span className="text-xs text-ink-secondary">
                  LLM key not configured — statistical results remain fully available
                </span>
              )}
            </div>
            <div className="flex flex-col gap-3 sm:flex-row">
              <label htmlFor="insight-question" className="visually-hidden">
                Question about this dataset
              </label>
              <input
                id="insight-question"
                type="text"
                value={insightQuestion}
                onChange={(e) => setInsightQuestion(e.target.value)}
                placeholder="Ask a question about these computed statistics (optional)…"
                className="h-10 flex-1 rounded-xl border border-surface-border bg-surface-bg px-3 text-sm text-ink-primary"
              />
              <button
                type="button"
                disabled={loadingInsights}
                onClick={() => void handleGenerateInsights()}
                className="inline-flex h-10 items-center justify-center gap-2 rounded-xl border border-surface-border bg-surface-bg px-4 text-sm font-semibold text-ink-primary hover:border-brand-primary/40 hover:text-brand-primary disabled:opacity-50"
              >
                {loadingInsights && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
                Explain with AI
              </button>
            </div>
            {insights?.note && (
              <StatusBanner tone="warning" title="AI explanation notice" description={insights.note} />
            )}
            {insights?.ai_available && (
              <div className="space-y-3 rounded-xl border border-surface-border bg-surface-bg p-4 text-sm">
                {(language === "both" || language === "en") && insights.sections.english && (
                  <p className="whitespace-pre-wrap leading-relaxed text-ink-primary">
                    {insights.sections.english}
                  </p>
                )}
                {(language === "both" || language === "te") && insights.sections.telugu && (
                  <p lang="te" className="whitespace-pre-wrap border-t border-surface-border pt-3 text-ink-primary">
                    {insights.sections.telugu}
                  </p>
                )}
              </div>
            )}
          </section>

          {/* Column Metadata & Missing Values */}
          <section className="space-y-3 rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm">
            <h2 className="text-base font-semibold text-ink-primary">Columns &amp; Missing Values</h2>
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-xs">
                <thead>
                  <tr className="border-b border-surface-border text-left text-ink-secondary">
                    <th scope="col" className="py-2 pr-4 font-medium">Column</th>
                    <th scope="col" className="py-2 pr-4 font-medium">Kind</th>
                    <th scope="col" className="py-2 pr-4 font-medium">Dtype</th>
                    <th scope="col" className="py-2 pr-4 font-medium">Missing</th>
                    <th scope="col" className="py-2 font-medium">Unique</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-surface-border">
                  {analysis.columns.map((col) => (
                    <tr key={col.name}>
                      <td className="py-2 pr-4 font-medium text-ink-primary">{col.name}</td>
                      <td className="py-2 pr-4 capitalize text-ink-secondary">{col.kind}</td>
                      <td className="py-2 pr-4 font-mono text-ink-secondary">{col.dtype}</td>
                      <td className="py-2 pr-4 text-ink-primary">
                        {col.null_count} ({col.null_percent}%)
                      </td>
                      <td className="py-2 text-ink-secondary">{col.unique_count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {/* Descriptive Statistics */}
          {analysis.descriptive_stats.length > 0 && (
            <section className="space-y-3 rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm">
              <h2 className="text-base font-semibold text-ink-primary">Descriptive Statistics (Numeric)</h2>
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-surface-border text-left text-ink-secondary">
                      <th scope="col" className="py-2 pr-3 font-medium">Column</th>
                      <th scope="col" className="py-2 pr-3 font-medium">Count</th>
                      <th scope="col" className="py-2 pr-3 font-medium">Mean</th>
                      <th scope="col" className="py-2 pr-3 font-medium">Std</th>
                      <th scope="col" className="py-2 pr-3 font-medium">Min</th>
                      <th scope="col" className="py-2 pr-3 font-medium">Median</th>
                      <th scope="col" className="py-2 pr-3 font-medium">Max</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-surface-border font-mono">
                    {analysis.descriptive_stats.map((row) => (
                      <tr key={row.column}>
                        <td className="py-2 pr-3 font-sans font-medium text-ink-primary">{row.column}</td>
                        <td className="py-2 pr-3">{row.count}</td>
                        <td className="py-2 pr-3">{row.mean ?? "—"}</td>
                        <td className="py-2 pr-3">{row.std ?? "—"}</td>
                        <td className="py-2 pr-3">{row.min ?? "—"}</td>
                        <td className="py-2 pr-3">{row.median ?? "—"}</td>
                        <td className="py-2 pr-3">{row.max ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {/* Categorical Distributions */}
          {analysis.categorical_distributions.length > 0 && (
            <section className="space-y-4 rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm">
              <h2 className="text-base font-semibold text-ink-primary">Categorical Value Distributions</h2>
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                {analysis.categorical_distributions.map((dist) => (
                  <div key={dist.column} className="rounded-xl border border-surface-border bg-surface-bg p-4">
                    <p className="text-xs font-semibold text-ink-primary">
                      {dist.column} <span className="font-normal text-ink-secondary">({dist.unique_count} unique)</span>
                    </p>
                    <ul className="mt-2.5 space-y-1.5 text-xs">
                      {dist.values.map((v) => (
                        <li key={v.label} className="flex items-center justify-between gap-2">
                          <span className="truncate text-ink-primary">{v.label}</span>
                          <span className="shrink-0 font-mono text-ink-secondary">
                            {v.count} ({v.percent}%)
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* Dataset Preview Table */}
          <section className="space-y-3 rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm">
            <h2 className="text-base font-semibold text-ink-primary">
              Dataset Preview (first {analysis.preview.length} rows)
            </h2>
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-xs">
                <thead>
                  <tr className="border-b border-surface-border text-left text-ink-secondary">
                    {analysis.columns.map((col) => (
                      <th key={col.name} scope="col" className="whitespace-nowrap py-2 pr-4 font-medium">
                        {col.name}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-surface-border">
                  {analysis.preview.map((row, idx) => (
                    <tr key={idx}>
                      {analysis.columns.map((col) => (
                        <td key={col.name} className="whitespace-nowrap py-2 pr-4 text-ink-primary">
                          {row[col.name] === null || row[col.name] === undefined
                            ? <span className="italic text-ink-secondary">null</span>
                            : String(row[col.name])}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
