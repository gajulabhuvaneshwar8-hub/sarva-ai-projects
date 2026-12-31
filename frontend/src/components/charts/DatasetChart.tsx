import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { ChartDataResponse } from "../../types/api";

const PALETTE = [
  "#2563EB",
  "#0EA5E9",
  "#10B981",
  "#F59E0B",
  "#8B5CF6",
  "#EC4899",
  "#14B8A6",
  "#64748B",
];

function correlationColor(value: number | null): string {
  if (value === null) return "transparent";
  const clamped = Math.max(-1, Math.min(1, value));
  const alpha = Math.abs(clamped) * 0.72;
  return clamped >= 0
    ? `rgba(37, 99, 235, ${alpha.toFixed(2)})`
    : `rgba(225, 29, 72, ${alpha.toFixed(2)})`;
}

export function DatasetChart({ chart }: { chart: ChartDataResponse }) {
  if (chart.chart_type === "heatmap" && chart.heatmap) {
    const { columns, matrix } = chart.heatmap;
    return (
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-xs">
          <caption className="mb-2 text-left text-xs text-ink-secondary">
            Pearson correlation matrix (−1.0 negative to +1.0 positive)
          </caption>
          <thead>
            <tr>
              <th scope="col" className="border border-surface-border bg-surface-subtle p-2 text-left">
                Column
              </th>
              {columns.map((col) => (
                <th
                  key={col}
                  scope="col"
                  className="border border-surface-border bg-surface-subtle p-2 text-center font-medium text-ink-primary"
                >
                  {col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {columns.map((rowCol, rIdx) => (
              <tr key={rowCol}>
                <th
                  scope="row"
                  className="border border-surface-border bg-surface-subtle p-2 text-left font-medium text-ink-primary whitespace-nowrap"
                >
                  {rowCol}
                </th>
                {columns.map((cCol, cIdx) => {
                  const val = matrix[rIdx]?.[cIdx] ?? null;
                  const darkText = val === null || Math.abs(val) < 0.55;
                  return (
                    <td
                      key={cCol}
                      style={{ backgroundColor: correlationColor(val) }}
                      className={`border border-surface-border p-2 text-center font-mono ${
                        darkText ? "text-ink-primary" : "text-white"
                      }`}
                    >
                      {val === null ? "—" : val.toFixed(2)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  if (!chart.series || chart.series.length === 0) {
    return (
      <p className="py-10 text-center text-sm text-ink-secondary">
        No chartable data points returned for this column selection.
      </p>
    );
  }

  if (chart.chart_type === "bar" || chart.chart_type === "histogram") {
    return (
      <div className="h-80 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={chart.series} margin={{ top: 10, right: 20, left: 0, bottom: 32 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--color-border)" />
            <XAxis
              dataKey="label"
              tick={{ fontSize: 11, fill: "var(--color-text-secondary)" }}
              angle={-25}
              textAnchor="end"
              height={60}
            />
            <YAxis tick={{ fontSize: 11, fill: "var(--color-text-secondary)" }} />
            <Tooltip />
            <Bar dataKey="value" fill="#2563EB" radius={[6, 6, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    );
  }

  if (chart.chart_type === "line") {
    return (
      <div className="h-80 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={chart.series} margin={{ top: 10, right: 20, left: 0, bottom: 32 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--color-border)" />
            <XAxis
              dataKey="label"
              tick={{ fontSize: 11, fill: "var(--color-text-secondary)" }}
              angle={-25}
              textAnchor="end"
              height={60}
            />
            <YAxis tick={{ fontSize: 11, fill: "var(--color-text-secondary)" }} />
            <Tooltip />
            <Line
              type="monotone"
              dataKey="value"
              stroke="#2563EB"
              strokeWidth={2}
              dot={{ r: 2.5 }}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    );
  }

  if (chart.chart_type === "pie") {
    return (
      <div className="h-80 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Pie
              data={chart.series}
              dataKey="value"
              nameKey="label"
              cx="50%"
              cy="50%"
              outerRadius={105}
              label={({ name, percent }) => `${name} (${((percent ?? 0) * 100).toFixed(0)}%)`}
            >
              {chart.series.map((_, idx) => (
                <Cell key={idx} fill={PALETTE[idx % PALETTE.length]} />
              ))}
            </Pie>
            <Tooltip />
            <Legend />
          </PieChart>
        </ResponsiveContainer>
      </div>
    );
  }

  if (chart.chart_type === "scatter") {
    return (
      <div className="h-80 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <ScatterChart margin={{ top: 10, right: 20, left: 0, bottom: 16 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--color-border)" />
            <XAxis
              type="number"
              dataKey="x"
              name={chart.x_column ?? "X"}
              tick={{ fontSize: 11, fill: "var(--color-text-secondary)" }}
            />
            <YAxis
              type="number"
              dataKey="y"
              name={chart.y_column ?? "Y"}
              tick={{ fontSize: 11, fill: "var(--color-text-secondary)" }}
            />
            <Tooltip cursor={{ strokeDasharray: "3 3" }} />
            <Scatter data={chart.series} fill="#2563EB" />
          </ScatterChart>
        </ResponsiveContainer>
      </div>
    );
  }

  return null;
}
