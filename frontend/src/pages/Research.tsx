import { useEffect, useState, type FormEvent } from "react";
import { AlertTriangle, ExternalLink, Globe, Loader2, Search, ShieldAlert } from "lucide-react";
import { useAuth } from "../contexts/AuthContext";
import { usePreferences } from "../contexts/PreferencesContext";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import { fetchResearchStatus, runWebResearch } from "../services/api";
import type { ResearchSearchResponse, ResearchStatusResponse } from "../types/api";
import { ModuleHeader } from "../components/common/ModuleHeader";
import {
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  StatusBanner,
} from "../components/common/StateViews";

const QUALITY_BADGE_STYLES: Record<"High" | "Medium" | "Low", string> = {
  High: "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300",
  Medium:
    "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300",
  Low: "border-red-200 bg-red-50 text-red-800 dark:border-red-800 dark:bg-red-950/40 dark:text-red-300",
};

export default function Research() {
  useDocumentTitle("Web Research");
  const { accessToken } = useAuth();
  const { language } = usePreferences();

  const [query, setQuery] = useState("");
  const [status, setStatus] = useState<ResearchStatusResponse | null>(null);
  const [result, setResult] = useState<ResearchSearchResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchResearchStatus()
      .then(setStatus)
      .catch(() => setStatus(null));
  }, []);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const trimmed = query.trim();
    if (!trimmed || !accessToken) return;
    setLoading(true);
    setError(null);
    try {
      const data = await runWebResearch(accessToken, {
        query: trimmed,
        max_results: 5,
        language_preference: language,
        synthesize: true,
      });
      setResult(data);
    } catch (err) {
      setResult(null);
      setError(err instanceof Error ? err.message : "Web research request failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6 pb-8">
      <ModuleHeader
        icon={Globe}
        title="Web Research"
        teluguTitle="వెబ్ పరిశోధన"
        badge="Source-Ranked"
        subtitle="Search live web sources ranked by domain authority (High / Medium / Low) with citation-grounded English and Telugu summaries."
      />

      {status && !status.configured && (
        <StatusBanner
          tone="warning"
          title="Search API key not configured on backend"
          description={
            status.diagnostic ||
            (status.missing_env_vars.length > 0
              ? `Active search provider "${status.provider}" requires ${status.missing_env_vars.join(", ")} in backend/.env. SarvaAI never invents URLs or citations.`
              : `Active search provider "${status.provider}" is not currently configured on the server. SarvaAI never invents URLs or citations.`)
          }
        />
      )}

      <form
        onSubmit={handleSubmit}
        className="flex flex-col gap-3 rounded-2xl border border-surface-border bg-surface-card p-5 shadow-sm sm:flex-row"
      >
        <div className="relative flex-1">
          <label htmlFor="research-query" className="visually-hidden">
            Web research query
          </label>
          <Search
            className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-secondary"
            aria-hidden="true"
          />
          <input
            id="research-query"
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Enter a current topic or research question…"
            className="h-10 w-full rounded-xl border border-surface-border bg-surface-bg pl-9 pr-3 text-sm text-ink-primary placeholder:text-ink-secondary"
          />
        </div>
        <button
          type="submit"
          disabled={loading || query.trim().length < 2 || (status !== null && !status.configured)}
          className="inline-flex h-10 items-center justify-center gap-2 rounded-xl bg-brand-primary px-5 text-sm font-semibold text-white hover:bg-brand-hover transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
        >
          {loading && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
          {loading ? "Searching…" : "Search Web"}
        </button>
      </form>

      {error && <ErrorState title="Research search failed" message={error} />}

      {loading ? (
        <LoadingSkeleton lines={5} />
      ) : result ? (
        <div className="space-y-6">
          {!result.evidence_sufficient && result.evidence_warning && (
            <div
              role="alert"
              className="flex items-start gap-3 rounded-xl border border-red-200 bg-red-50/70 p-4 text-xs text-red-900 dark:border-red-900/60 dark:bg-red-950/30 dark:text-red-200"
            >
              <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0" aria-hidden="true" />
              <div className="space-y-1">
                <p className="font-semibold">Insufficient reliable evidence</p>
                <p className="leading-relaxed">{result.evidence_warning}</p>
                {result.fallback_triggered && (
                  <p className="text-[11px] opacity-90">
                    SarvaAI automatically ran a secondary search restricted to authoritative
                    government, academic, research, and established news domains, but reliable
                    independent evidence was still insufficient.
                  </p>
                )}
              </div>
            </div>
          )}

          {result.conflicting_evidence && result.conflicting_evidence.length > 0 && (
            <div
              role="alert"
              className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50/70 p-4 text-xs text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200"
            >
              <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0" aria-hidden="true" />
              <div className="space-y-1">
                <p className="font-semibold">Conflicting evidence detected</p>
                {result.conflicting_evidence.map((msg, i) => (
                  <p key={i} className="leading-relaxed">
                    {msg}
                  </p>
                ))}
              </div>
            </div>
          )}

          {result.outdated_warning && (
            <StatusBanner
              tone="warning"
              title="Recency notice"
              description={result.outdated_warning}
            />
          )}

          {result.evidence_breakdown && (
            <section
              aria-label="Evidence verification breakdown"
              className="rounded-2xl border border-surface-border bg-surface-card p-4 shadow-sm space-y-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                  Retrieved Sources vs. Verified Independent Evidence
                </h2>
                {result.queries_executed && result.queries_executed.length > 1 && (
                  <span className="text-[11px] text-ink-secondary">
                    {result.queries_executed.length} targeted queries run
                    {result.fallback_triggered ? " · authoritative fallback used" : ""}
                  </span>
                )}
              </div>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-5 text-xs">
                {[
                  {
                    label: "Primary Official / Research",
                    value: result.evidence_breakdown.high_primary ?? 0,
                    tone: "text-emerald-700 dark:text-emerald-300",
                  },
                  {
                    label: "Established News (Secondary)",
                    value: result.evidence_breakdown.high_secondary ?? 0,
                    tone: "text-emerald-700 dark:text-emerald-300",
                  },
                  {
                    label: "Company Claims (Non-Indep.)",
                    value: result.evidence_breakdown.company_claims ?? 0,
                    tone: "text-amber-700 dark:text-amber-300",
                  },
                  {
                    label: "Reference / Secondary",
                    value: result.evidence_breakdown.medium_secondary ?? 0,
                    tone: "text-amber-700 dark:text-amber-300",
                  },
                  {
                    label: "Low / Unverified",
                    value: result.evidence_breakdown.low_unverified ?? 0,
                    tone: "text-red-700 dark:text-red-300",
                  },
                ].map((stat) => (
                  <div
                    key={stat.label}
                    className="rounded-xl border border-surface-border bg-surface-bg p-2.5"
                  >
                    <p className="text-[11px] leading-snug text-ink-secondary">{stat.label}</p>
                    <p className={`mt-0.5 text-lg font-bold ${stat.tone}`}>{stat.value}</p>
                  </div>
                ))}
              </div>
              <p className="text-[11px] text-ink-secondary">
                Claim labels used in summaries: <strong>[Verified Fact]</strong> (primary or
                independent evidence), <strong>[Company Claim]</strong> (self-published
                announcement), <strong>[Estimate]</strong>, <strong>[Prediction]</strong>, and{" "}
                <strong>[Opinion]</strong>.
              </p>
            </section>
          )}

          {result.unsupported_statistics.length > 0 && (
            <div
              role="alert"
              className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50/70 p-4 text-xs text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200"
            >
              <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0" aria-hidden="true" />
              <div>
                <p className="font-semibold">Unsupported statistics flagged</p>
                <p className="mt-0.5 leading-relaxed">
                  The summary mentioned figure(s) not present verbatim in the retrieved snippets:{" "}
                  <span className="font-mono font-semibold">
                    {result.unsupported_statistics.join(", ")}
                  </span>
                  . Do not treat these as verified facts without checking the primary source.
                </p>
              </div>
            </div>
          )}

          {result.synthesis_note && result.unsupported_statistics.length === 0 && (
            <StatusBanner
              tone="warning"
              title="Synthesis notice"
              description={result.synthesis_note}
            />
          )}

          {result.synthesis_available && (
            <article className="space-y-4 rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-secondary">
                <span className="font-semibold uppercase tracking-wider text-brand-primary">
                  Source-Grounded Summary
                </span>
                <span>
                  Provider: {result.provider}
                  {result.model_name ? ` · ${result.model_name}` : ""} ·{" "}
                  {new Date(result.retrieved_at).toLocaleString()}
                </span>
              </div>

              {(language === "both" || language === "en") && result.sections.english && (
                <section className="space-y-1.5">
                  <h2 className="text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                    Section 1 · Simple English
                  </h2>
                  <p className="whitespace-pre-wrap text-sm leading-relaxed text-ink-primary">
                    {result.sections.english}
                  </p>
                </section>
              )}

              {(language === "both" || language === "te") && result.sections.telugu && (
                <section lang="te" className="space-y-1.5 border-t border-surface-border pt-4">
                  <h2
                    lang="en"
                    className="text-xs font-semibold uppercase tracking-wider text-ink-secondary"
                  >
                    Section 2 · Simple Telugu
                  </h2>
                  <p className="whitespace-pre-wrap text-sm text-ink-primary">
                    {result.sections.telugu}
                  </p>
                </section>
              )}

              {result.sections.additional && (
                <section className="rounded-xl border border-surface-border bg-surface-bg p-4 space-y-1">
                  <h2 className="text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                    Section 3 · Additional Information
                  </h2>
                  <p className="whitespace-pre-wrap text-xs leading-relaxed text-ink-secondary">
                    {result.sections.additional}
                  </p>
                </section>
              )}
            </article>
          )}

          <section className="space-y-3">
            <div className="space-y-1">
              <h2 className="text-sm font-semibold text-ink-primary">
                Retrieved Sources Ranked by Authority ({result.sources.length})
              </h2>
              {result.quality_disclaimer && (
                <p className="text-xs text-ink-secondary">{result.quality_disclaimer}</p>
              )}
            </div>
            {result.sources.length === 0 ? (
              <EmptyState
                icon={Globe}
                title="No reliable sources returned"
                description="Try refining your search query."
              />
            ) : (
              <ul className="space-y-3">
                {result.sources.map((src) => (
                  <li
                    key={src.url}
                    className="rounded-xl border border-surface-border bg-surface-card p-4 shadow-sm"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <a
                          href={src.url}
                          target="_blank"
                          rel="noreferrer noopener"
                          className="inline-flex items-center gap-1.5 text-sm font-semibold text-brand-primary hover:underline"
                        >
                          <span className="truncate">
                            [{src.index}] {src.title}
                          </span>
                          <ExternalLink className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                        </a>
                        <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-secondary">
                          <span className="font-mono font-medium text-ink-primary">
                            {src.domain || src.source}
                          </span>
                          <span aria-hidden="true">·</span>
                          <span>{src.quality_category}</span>
                          {src.source_type && (
                            <span className="rounded-md border border-surface-border bg-surface-bg px-1.5 py-0.5 text-[10px] font-medium text-ink-primary">
                              {src.source_type}
                            </span>
                          )}
                          {src.is_outdated && (
                            <span className="rounded-md border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300">
                              Older Source
                            </span>
                          )}
                          <span aria-hidden="true">·</span>
                          <span>{src.published_at ? `Published: ${src.published_at}` : "Date not provided"}</span>
                          {src.author_detected && (
                            <>
                              <span aria-hidden="true">·</span>
                              <span>Author: {src.author_detected}</span>
                            </>
                          )}
                        </div>
                      </div>
                      <span
                        className={`inline-flex shrink-0 items-center rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                          QUALITY_BADGE_STYLES[src.quality_level]
                        }`}
                      >
                        {src.quality_level} Quality
                      </span>
                    </div>
                    <p className="mt-2 text-xs leading-relaxed text-ink-secondary">{src.snippet}</p>
                    {(src.quality_reason || (src.quality_factors && src.quality_factors.length > 0)) && (
                      <div className="mt-2 rounded-lg border border-surface-border/70 bg-surface-bg p-2.5 text-[11px] text-ink-secondary space-y-1">
                        {src.quality_reason && (
                          <p>
                            <strong className="text-ink-primary">Why this rating:</strong>{" "}
                            {src.quality_reason}
                          </p>
                        )}
                        {src.quality_factors && src.quality_factors.length > 0 && (
                          <ul className="list-disc pl-4 space-y-0.5">
                            {src.quality_factors.map((f, fi) => (
                              <li key={fi}>{f}</li>
                            ))}
                          </ul>
                        )}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      ) : (
        <EmptyState
          icon={Globe}
          title="Search ranked web sources"
          description="Official government, academic, research, official documentation, and established news domains are prioritized. Every result displays its domain and High / Medium / Low authority label."
        />
      )}
    </div>
  );
}
