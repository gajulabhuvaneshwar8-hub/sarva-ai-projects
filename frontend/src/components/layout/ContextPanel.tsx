import { useEffect, useState } from "react";
import { CheckCircle2, FileText, Globe2, Loader2, RefreshCw, Server, X } from "lucide-react";
import { usePreferences } from "../../contexts/PreferencesContext";
import { useWorkspace } from "../../contexts/WorkspaceContext";
import { fetchReadiness } from "../../services/api";
import type { ReadinessResponse } from "../../types/api";
import { formatFileSize } from "../../utils/files";

export function ContextPanel() {
  const { language, contextPanelOpen, setContextPanelOpen } = usePreferences();
  const { stagedFiles } = useWorkspace();
  const [readiness, setReadiness] = useState<ReadinessResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadReadiness = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchReadiness();
      setReadiness(data);
    } catch {
      setReadiness(null);
      setError("Backend API offline or unreachable.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (contextPanelOpen && !readiness && !loading) {
      void loadReadiness();
    }
  }, [contextPanelOpen, readiness, loading]);

  if (!contextPanelOpen) return null;

  const languageLabel =
    language === "both"
      ? "Simple English + Telugu"
      : language === "te"
        ? "Simple Telugu only"
        : "Simple English only";

  return (
    <aside
      aria-label="Session context panel"
      className="hidden xl:flex xl:w-80 xl:shrink-0 xl:flex-col border-l border-surface-border bg-surface-card sticky top-0 h-dvh"
    >
      <div className="flex h-16 items-center justify-between border-b border-surface-border px-4">
        <h2 className="text-sm font-semibold text-ink-primary">Workspace Context</h2>
        <button
          type="button"
          onClick={() => setContextPanelOpen(false)}
          aria-label="Close context panel"
          className="rounded-lg p-1.5 text-ink-secondary hover:bg-surface-subtle hover:text-ink-primary"
        >
          <X className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>

      <div className="flex-1 space-y-5 overflow-y-auto p-4 text-sm">
        <section className="rounded-xl border border-surface-border bg-surface-bg p-3.5">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-ink-secondary">
            <Globe2 className="h-3.5 w-3.5" aria-hidden="true" />
            Answer Format
          </div>
          <p className="mt-2 text-sm font-medium text-ink-primary">{languageLabel}</p>
          <p className="mt-1 text-xs text-ink-secondary">
            Answers follow Section 1 (Simple English), Section 2 (Simple Telugu), and Section 3
            (Additional Information &amp; Sources).
          </p>
        </section>

        <section className="rounded-xl border border-surface-border bg-surface-bg p-3.5">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-ink-secondary">
            <FileText className="h-3.5 w-3.5" aria-hidden="true" />
            Staged Files ({stagedFiles.length})
          </div>
          {stagedFiles.length === 0 ? (
            <p className="mt-2 text-xs text-ink-secondary">
              No files attached yet. Upload files from the composer or Document Library.
            </p>
          ) : (
            <ul className="mt-2 space-y-1.5">
              {stagedFiles.map((file) => (
                <li
                  key={file.id}
                  className="flex items-center justify-between gap-2 rounded-lg bg-surface-card px-2.5 py-1.5 text-xs border border-surface-border"
                >
                  <span className="truncate font-medium text-ink-primary">{file.name}</span>
                  <span className="shrink-0 text-ink-secondary">
                    {formatFileSize(file.sizeBytes)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="rounded-xl border border-surface-border bg-surface-bg p-3.5">
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-ink-secondary">
              <Server className="h-3.5 w-3.5" aria-hidden="true" />
              Backend API
            </span>
            <button
              type="button"
              onClick={() => void loadReadiness()}
              disabled={loading}
              aria-label="Refresh backend status"
              className="rounded-md p-1 text-ink-secondary hover:bg-surface-card hover:text-ink-primary disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
            </button>
          </div>
          {loading ? (
            <div className="mt-2 flex items-center gap-2 text-xs text-ink-secondary">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-brand-primary" aria-hidden="true" />
              Checking readiness…
            </div>
          ) : error ? (
            <p className="mt-2 text-xs text-amber-700 dark:text-amber-400">{error}</p>
          ) : readiness ? (
            <div className="mt-2 space-y-1.5 text-xs">
              <p className="flex items-center gap-1.5 font-medium text-ink-primary">
                <CheckCircle2
                  className={`h-3.5 w-3.5 ${
                    readiness.status === "ready" ? "text-emerald-600" : "text-amber-600"
                  }`}
                  aria-hidden="true"
                />
                API: {readiness.status} · DB: {readiness.database}
              </p>
              <p className="text-ink-secondary">
                {readiness.missing_credentials.length} external credential(s) unconfigured.
              </p>
            </div>
          ) : null}
        </section>
      </div>
    </aside>
  );
}
