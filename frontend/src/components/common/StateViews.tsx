import type { ReactNode } from "react";
import { AlertCircle, Info, RefreshCw, type LucideIcon } from "lucide-react";

export function LoadingSkeleton({ lines = 3 }: { lines?: number }) {
  return (
    <div
      className="space-y-3 rounded-xl border border-surface-border bg-surface-card p-5"
      role="status"
      aria-label="Loading content"
    >
      <div className="h-4 w-1/3 animate-pulse rounded bg-surface-subtle" />
      {Array.from({ length: lines }).map((_, idx) => (
        <div
          key={idx}
          className={`h-3 animate-pulse rounded bg-surface-subtle ${
            idx === lines - 1 ? "w-2/3" : "w-full"
          }`}
        />
      ))}
    </div>
  );
}

interface EmptyStateProps {
  icon: LucideIcon;
  title: string;
  description: string;
  badge?: string;
  action?: ReactNode;
}

export function EmptyState({ icon: Icon, title, description, badge, action }: EmptyStateProps) {
  return (
    <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-surface-border bg-surface-card px-6 py-12 text-center">
      <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-brand-soft text-brand-primary">
        <Icon className="h-6 w-6" aria-hidden="true" />
      </div>
      {badge && (
        <span className="mt-4 inline-flex items-center rounded-full border border-surface-border bg-surface-subtle px-2.5 py-0.5 text-[11px] font-medium text-ink-secondary">
          {badge}
        </span>
      )}
      <h3 className="mt-3 text-base font-semibold text-ink-primary">{title}</h3>
      <p className="mt-1.5 max-w-md text-sm text-ink-secondary">{description}</p>
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

interface ErrorStateProps {
  title?: string;
  message: string;
  onRetry?: () => void;
}

export function ErrorState({
  title = "Unable to load data",
  message,
  onRetry,
}: ErrorStateProps) {
  return (
    <div
      role="alert"
      className="flex flex-col items-start gap-3 rounded-xl border border-red-200 bg-red-50/70 p-4 dark:border-red-900/60 dark:bg-red-950/30 sm:flex-row sm:items-center sm:justify-between"
    >
      <div className="flex items-start gap-3">
        <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-red-600 dark:text-red-400" aria-hidden="true" />
        <div>
          <p className="text-sm font-semibold text-red-900 dark:text-red-200">{title}</p>
          <p className="mt-0.5 text-xs text-red-800 dark:text-red-300">{message}</p>
        </div>
      </div>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex items-center gap-1.5 rounded-lg border border-red-300 bg-white px-3 py-1.5 text-xs font-medium text-red-700 hover:bg-red-50 dark:border-red-800 dark:bg-red-950 dark:text-red-200 dark:hover:bg-red-900/50"
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          Retry
        </button>
      )}
    </div>
  );
}

export function StatusBanner({
  title,
  description,
  tone = "info",
}: {
  title: string;
  description: string;
  tone?: "info" | "warning";
}) {
  const styles =
    tone === "warning"
      ? "border-amber-200 bg-amber-50/70 text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200"
      : "border-blue-200 bg-brand-soft text-ink-primary dark:border-blue-900/50";
  const iconColor =
    tone === "warning"
      ? "text-amber-600 dark:text-amber-400"
      : "text-brand-primary";

  return (
    <div className={`flex items-start gap-3 rounded-xl border p-4 ${styles}`}>
      <Info className={`mt-0.5 h-4 w-4 shrink-0 ${iconColor}`} aria-hidden="true" />
      <div className="min-w-0 text-sm">
        <p className="font-semibold">{title}</p>
        <p className="mt-0.5 text-xs leading-relaxed text-ink-secondary">{description}</p>
      </div>
    </div>
  );
}
