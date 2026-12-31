import { useEffect, useState, type FormEvent } from "react";
import { AlertTriangle, CloudSun, ExternalLink, Leaf, Loader2, Sprout } from "lucide-react";
import { useAuth } from "../contexts/AuthContext";
import { usePreferences } from "../contexts/PreferencesContext";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import { ApiError, askAgricultureApi, fetchAgricultureStatus } from "../services/api";
import type { AgricultureAskResponse, AgricultureStatusResponse } from "../types/api";
import { isSafeUrl } from "../utils/url";
import { ModuleHeader } from "../components/common/ModuleHeader";
import { LanguageSelector } from "../components/common/LanguageSelector";
import { StructuredMarkdown } from "../components/common/StructuredMarkdown";
import { CropDiseaseScanner } from "../components/agriculture/CropDiseaseScanner";
import {
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  StatusBanner,
} from "../components/common/StateViews";

function regionBadgeStyle(group?: string | null): string {
  if (group === "telangana") {
    return "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300";
  }
  if (group === "national") {
    return "border-blue-200 bg-blue-50 text-blue-800 dark:border-blue-800 dark:bg-blue-950/40 dark:text-blue-300";
  }
  if (group === "andhra_pradesh" || group === "other_state") {
    return "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300";
  }
  if (group === "international") {
    return "border-indigo-200 bg-indigo-50 text-indigo-800 dark:border-indigo-800 dark:bg-indigo-950/40 dark:text-indigo-300";
  }
  return "border-surface-border bg-surface-bg text-ink-secondary";
}

export default function Agriculture() {
  useDocumentTitle("Agriculture AI");
  const { accessToken } = useAuth();
  const { language, setLanguage } = usePreferences();

  const [status, setStatus] = useState<AgricultureStatusResponse | null>(null);
  const [activeTab, setActiveTab] = useState<"advisory" | "scanner">("advisory");
  const [question, setQuestion] = useState("");
  const [crop, setCrop] = useState("");
  const [location, setLocation] = useState("");
  const [soilType, setSoilType] = useState("");
  const [growthStage, setGrowthStage] = useState("");
  const [result, setResult] = useState<AgricultureAskResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchAgricultureStatus()
      .then(setStatus)
      .catch(() => setStatus(null));
  }, []);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const trimmed = question.trim();
    if (trimmed.length < 3 || !accessToken) return;
    setLoading(true);
    setError(null);
    try {
      const data = await askAgricultureApi(accessToken, {
        question: trimmed,
        language,
        crop: crop.trim() || null,
        location: location.trim() || null,
        soil_type: soilType || null,
        growth_stage: growthStage.trim() || null,
      });
      setResult(data);
    } catch (err) {
      setResult(null);
      if (err instanceof ApiError && err.status === 429) {
        let cleaned = err.message.trim().replace(/^rate limit reached[:.!\s]*/i, "");
        cleaned = cleaned.replace(/\s*please wait[^.!?]*[.!?]?$/i, "").trim();
        cleaned = cleaned.replace(/\.+$/, ".");
        const baseMsg = cleaned
          ? /[.!?]$/.test(cleaned)
            ? cleaned
            : `${cleaned}.`
          : "";
        const waitNote = err.retryAfterSeconds
          ? ` Please wait about ${err.retryAfterSeconds} second(s) before trying again.`
          : " Please wait a moment before trying again.";
        setError(baseMsg ? `Rate limit reached: ${baseMsg}${waitNote}` : `Rate limit reached.${waitNote}`);
      } else {
        setError(err instanceof Error ? err.message : "Agriculture request failed.");
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6 pb-8">
      <ModuleHeader
        icon={Sprout}
        title="Agriculture Assistant"
        teluguTitle="వ్యవసాయ సహాయకుడు"
        badge="Grounded Advisory"
        subtitle="Crop, soil, irrigation, pest guidance, and harvesting insights grounded in web research and live weather."
      />

      <StatusBanner
        tone="warning"
        title="Advisory disclaimer"
        description="Agricultural recommendations are informational only and must be verified with local agricultural officers, KVK, or extension services. SarvaAI does not invent official recommendations or pesticide dosages."
      />

      <div
        role="tablist"
        aria-label="Agriculture tools"
        className="flex flex-wrap gap-2 rounded-xl border border-surface-border bg-surface-card p-1.5 shadow-sm"
      >
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "advisory"}
          onClick={() => setActiveTab("advisory")}
          className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold transition-colors ${
            activeTab === "advisory"
              ? "bg-brand-primary text-white shadow-sm"
              : "text-ink-secondary hover:bg-surface-bg hover:text-ink-primary"
          }`}
        >
          <Sprout className="h-4 w-4" aria-hidden="true" />
          Grounded Advisory
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "scanner"}
          onClick={() => setActiveTab("scanner")}
          className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold transition-colors ${
            activeTab === "scanner"
              ? "bg-brand-primary text-white shadow-sm"
              : "text-ink-secondary hover:bg-surface-bg hover:text-ink-primary"
          }`}
        >
          <Leaf className="h-4 w-4" aria-hidden="true" />
          Crop Disease Scanner
        </button>
      </div>

      {activeTab === "scanner" ? (
        <CropDiseaseScanner />
      ) : (
        <>
      {status && status.missing_env_vars.length > 0 && (
        <StatusBanner
          title="Some live integrations are not configured"
          description={
            !status.research_configured && status.search_diagnostic
              ? `${status.search_diagnostic} (Unconfigured: ${status.missing_env_vars.join(", ")}.)`
              : `Unconfigured keys in backend/.env: ${status.missing_env_vars.join(", ")}. Any unavailable data source will be reported honestly in the response.`
          }
        />
      )}

      <form
        onSubmit={handleSubmit}
        className="rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm space-y-5"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-base font-semibold text-ink-primary">Ask an Agriculture Question</h2>
          <LanguageSelector value={language} onChange={setLanguage} size="sm" />
        </div>

        <div>
          <label htmlFor="agri-question" className="block text-xs font-medium text-ink-secondary">
            Question *
          </label>
          <textarea
            id="agri-question"
            rows={3}
            required
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="e.g., What should I monitor during flowering stage of paddy if humidity is high?"
            className="mt-1.5 w-full rounded-xl border border-surface-border bg-surface-bg p-3 text-sm text-ink-primary placeholder:text-ink-secondary"
          />
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <label htmlFor="agri-crop" className="block text-xs font-medium text-ink-secondary">
              Crop (optional)
            </label>
            <input
              id="agri-crop"
              type="text"
              value={crop}
              onChange={(e) => setCrop(e.target.value)}
              placeholder="e.g., Paddy, Cotton"
              className="mt-1.5 h-10 w-full rounded-lg border border-surface-border bg-surface-bg px-3 text-sm text-ink-primary"
            />
          </div>
          <div>
            <label htmlFor="agri-location" className="block text-xs font-medium text-ink-secondary">
              Location / City (optional)
            </label>
            <input
              id="agri-location"
              type="text"
              value={location}
              onChange={(e) => setLocation(e.target.value)}
              placeholder="e.g., Guntur"
              className="mt-1.5 h-10 w-full rounded-lg border border-surface-border bg-surface-bg px-3 text-sm text-ink-primary"
            />
          </div>
          <div>
            <label htmlFor="agri-soil" className="block text-xs font-medium text-ink-secondary">
              Soil Type (optional)
            </label>
            <select
              id="agri-soil"
              value={soilType}
              onChange={(e) => setSoilType(e.target.value)}
              className="mt-1.5 h-10 w-full rounded-lg border border-surface-border bg-surface-bg px-3 text-sm text-ink-primary"
            >
              <option value="">Select soil type…</option>
              <option value="black">Black soil (Regur)</option>
              <option value="red">Red soil</option>
              <option value="alluvial">Alluvial soil</option>
              <option value="sandy">Sandy / Loamy</option>
              <option value="laterite">Laterite</option>
            </select>
          </div>
          <div>
            <label htmlFor="agri-stage" className="block text-xs font-medium text-ink-secondary">
              Growth Stage (optional)
            </label>
            <input
              id="agri-stage"
              type="text"
              value={growthStage}
              onChange={(e) => setGrowthStage(e.target.value)}
              placeholder="e.g., Vegetative, Flowering"
              className="mt-1.5 h-10 w-full rounded-lg border border-surface-border bg-surface-bg px-3 text-sm text-ink-primary"
            />
          </div>
        </div>

        <button
          type="submit"
          disabled={loading || question.trim().length < 3}
          className="inline-flex h-10 items-center gap-2 rounded-xl bg-brand-primary px-5 text-sm font-semibold text-white hover:bg-brand-hover disabled:opacity-50 disabled:cursor-not-allowed"
        >
          {loading && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
          {loading ? "Checking sources & weather…" : "Get Grounded Guidance"}
        </button>
      </form>

      {error && <ErrorState title="Agriculture query failed" message={error} />}

      {loading ? (
        <LoadingSkeleton lines={5} />
      ) : result ? (
        <div className="space-y-5">
          {result.high_risk_warning && (
            <div
              role="alert"
              className="flex items-start gap-3 rounded-xl border border-red-200 bg-red-50/70 p-4 text-sm text-red-900 dark:border-red-900/60 dark:bg-red-950/30 dark:text-red-200"
            >
              <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0" aria-hidden="true" />
              <p className="text-xs leading-relaxed font-medium">{result.high_risk_warning}</p>
            </div>
          )}

          {result.unavailable_integrations.length > 0 && (
            <StatusBanner
              tone="warning"
              title="Unavailable integrations for this query"
              description={result.unavailable_integrations.join(" · ")}
            />
          )}

          {result.local_evidence_notice && (
            <StatusBanner
              tone="warning"
              title="Local regional evidence unavailable"
              description={result.local_evidence_notice}
            />
          )}

          {result.weather_context && (
            <section className="space-y-1.5 rounded-xl border border-surface-border bg-surface-card p-4 text-xs shadow-sm">
              <div className="flex flex-wrap items-center gap-3">
                <span className="inline-flex items-center gap-1.5 font-semibold text-brand-primary">
                  <CloudSun className="h-4 w-4" aria-hidden="true" />
                  Current Weather ({result.weather_context.city})
                </span>
                <span className="text-ink-primary font-medium">
                  {result.weather_context.temperature.toFixed(1)}
                  {result.weather_context.units === "imperial" ? "°F" : "°C"} ·{" "}
                  {result.weather_context.weather_condition}
                  {result.weather_context.humidity !== null &&
                    ` · ${result.weather_context.humidity}% RH`}
                </span>
                <span className="text-ink-secondary">
                  {result.weather_context.provider} · Observed{" "}
                  {result.weather_observation_ist
                    ? `${new Date(result.weather_observation_ist).toLocaleString()} (IST)`
                    : result.weather_context.observation_timestamp
                      ? result.weather_context.observation_timestamp
                      : "timestamp missing"}
                  {result.weather_observation_utc &&
                    ` · UTC ${new Date(result.weather_observation_utc).toISOString().replace("T", " ").slice(0, 16)}`}
                </span>
                {result.weather_freshness_status === "stale" || result.weather_stale ? (
                  <span className="rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[10px] font-semibold text-amber-800 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300">
                    Stale (&gt;3h)
                  </span>
                ) : result.weather_freshness_status === "uncertain" ? (
                  <span className="rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[10px] font-semibold text-amber-800 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300">
                    Freshness Uncertain
                  </span>
                ) : (
                  <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300">
                    Fresh
                  </span>
                )}
              </div>
              {result.weather_freshness_note && (
                <p className="text-[11px] font-medium text-amber-800 dark:text-amber-300">
                  Freshness note: {result.weather_freshness_note}
                </p>
              )}
              <p className="text-ink-secondary">
                <strong>Rainfall forecast:</strong>{" "}
                {result.rainfall_forecast_summary || "Unavailable for this request."}
              </p>
              <p className="text-[11px] text-ink-secondary">
                Note: Provider-observed weather and forecasts are distinct from actual user-supplied
                field conditions. Soil moisture, standing water depth, and unmeasured local rainfall
                are unavailable unless provided.
              </p>
            </section>
          )}

          {result.missing_field_info && result.missing_field_info.length > 0 && (
            <StatusBanner
              tone="warning"
              title="Missing weather or farm-field information"
              description={
                (language === "both" || language === "te") &&
                result.missing_info_telugu &&
                result.missing_info_telugu.length > 0
                  ? `${result.missing_field_info.join(" ")} — ${result.missing_info_telugu.join(" ")}`
                  : result.missing_field_info.join(" ")
              }
            />
          )}

          {result.invalid_citations && result.invalid_citations.length > 0 && (
            <div
              role="alert"
              className="flex items-start gap-3 rounded-xl border border-red-200 bg-red-50/70 p-4 text-xs text-red-900 dark:border-red-900/60 dark:bg-red-950/30 dark:text-red-200"
            >
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <div className="space-y-1">
                <p className="font-semibold">Invalid citation reference(s) detected</p>
                <p>{result.invalid_citations.join(" ")}</p>
              </div>
            </div>
          )}

          {result.verification_incomplete && (
            <StatusBanner
              tone="warning"
              title="Verification incomplete — not all claims could be checked"
              description={
                result.incomplete_reason ||
                "Some actionable claims exceeded verification limits and remain unverified."
              }
            />
          )}

          {result.bilingual_warnings && result.bilingual_warnings.length > 0 && (
            <StatusBanner
              tone="warning"
              title="Bilingual consistency check notice"
              description={result.bilingual_warnings.join(" ")}
            />
          )}

          {result.ai_available &&
            (language === "both" || language === "te") &&
            result.telugu_verification_notice && (
              <StatusBanner
                tone="info"
                title="Telugu claim verification note"
                description={result.telugu_verification_notice}
              />
            )}

          {result.ai_available && (
            <article className="space-y-4 rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm">
              {(language === "both" || language === "en") && result.sections.english && (
                <section className="space-y-1.5">
                  <h2 className="text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                    Section 1 · Simple English
                  </h2>
                  <StructuredMarkdown content={result.sections.english} />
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
                  <StructuredMarkdown content={result.sections.telugu} />
                </section>
              )}

              {result.sections.additional && (
                <section className="rounded-xl border border-surface-border bg-surface-bg p-4">
                  <h2 className="text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                    Section 3 · Additional Information
                  </h2>
                  <div className="mt-1">
                    <StructuredMarkdown content={result.sections.additional} compact />
                  </div>
                </section>
              )}
              <p className="border-t border-surface-border pt-3 text-xs text-ink-secondary">
                {result.disclaimer}
              </p>
            </article>
          )}

          {result.claim_verifications && result.claim_verifications.length > 0 && (
            <section className="space-y-3 rounded-2xl border border-surface-border bg-surface-card p-5 shadow-sm">
              <div className="space-y-1">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="text-sm font-semibold text-ink-primary">
                    Claim-Level Citation Verification ({result.claim_verifications.length})
                  </h2>
                  <div className="flex flex-wrap items-center gap-1.5 text-[10px] font-semibold">
                    <span className="rounded-full border border-surface-border bg-surface-bg px-2 py-0.5 text-ink-primary">
                      Detected: {result.total_claims_detected ?? result.claim_verifications.length}
                    </span>
                    <span
                      className={`rounded-full border px-2 py-0.5 ${
                        !result.verification_incomplete &&
                        (result.unverified_claims_count ?? 0) === 0 &&
                        (result.invalid_citations?.length ?? 0) === 0 &&
                        (result.bilingual_warnings?.length ?? 0) === 0
                          ? "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300"
                          : "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300"
                      }`}
                    >
                      Verified: {result.verified_claims_count ?? 0}
                    </span>
                    <span className="rounded-full border border-surface-border bg-surface-bg px-2 py-0.5 text-ink-secondary">
                      Unverified: {result.unverified_claims_count ?? 0}
                    </span>
                  </div>
                </div>
                <p className="text-xs text-ink-secondary">
                  Each actionable claim is checked against retrieved source excerpts — an official
                  domain alone never marks a claim as supported.
                </p>
              </div>
              <ul className="space-y-2.5">
                {result.claim_verifications.map((cv) => {
                  const badgeStyle =
                    cv.status === "Supported"
                      ? "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300"
                      : cv.status === "Partially Supported"
                        ? "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300"
                        : "border-red-200 bg-red-50 text-red-800 dark:border-red-900/60 dark:bg-red-950/40 dark:text-red-300";
                  return (
                    <li
                      key={cv.index}
                      className="rounded-xl border border-surface-border bg-surface-bg p-3 text-xs space-y-1"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="flex-1 text-ink-primary font-medium">
                          <StructuredMarkdown content={`Claim ${cv.index}: ${cv.claim}`} compact />
                        </div>
                        <span className={`shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${badgeStyle}`}>
                          {cv.status}
                        </span>
                      </div>
                      <p className="text-ink-secondary">
                        {cv.reason}
                        {cv.cited_indices.length > 0 &&
                          ` · Citations: ${cv.cited_indices.map((i) => `[${i}]`).join(", ")}`}
                      </p>
                      <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
                        {cv.region_label && (
                          <span className={`rounded-full border px-2 py-0.5 font-semibold ${regionBadgeStyle(cv.region_group)}`}>
                            {cv.region_label}
                          </span>
                        )}
                        {cv.crop && (
                          <span className="rounded-full border border-surface-border bg-surface-card px-2 py-0.5 text-ink-secondary">
                            Crop: {cv.crop}
                          </span>
                        )}
                        {cv.growth_stage && (
                          <span className="rounded-full border border-surface-border bg-surface-card px-2 py-0.5 text-ink-secondary">
                            Stage: {cv.growth_stage}
                          </span>
                        )}
                        {cv.quantities_checked && cv.quantities_checked.length > 0 && (
                          <span className="rounded-full border border-surface-border bg-surface-card px-2 py-0.5 font-mono text-ink-secondary">
                            Checked: {cv.quantities_checked.join(", ")}
                          </span>
                        )}
                      </div>
                      {cv.supporting_source_url && cv.supporting_source_title && (
                        <p className="text-[11px] text-ink-secondary">
                          Supporting source:{" "}
                          {isSafeUrl(cv.supporting_source_url) ? (
                            <a
                              href={cv.supporting_source_url.trim()}
                              target="_blank"
                              rel="noreferrer noopener"
                              className="font-medium text-brand-primary hover:underline"
                            >
                              {cv.supporting_source_title}
                            </a>
                          ) : (
                            <span className="font-medium text-ink-primary">
                              {cv.supporting_source_title}
                            </span>
                          )}
                        </p>
                      )}
                      {cv.supporting_passage && (
                        <blockquote className="rounded-lg border-l-2 border-brand-primary bg-surface-card px-3 py-1.5 text-[11px] italic text-ink-primary">
                          “{cv.supporting_passage}”
                        </blockquote>
                      )}
                    </li>
                  );
                })}
              </ul>
            </section>
          )}

          {result.sources.length > 0 && (
            <section className="space-y-2.5">
              <h2 className="text-sm font-semibold text-ink-primary">
                Retrieved Agricultural Sources ({result.sources.length})
              </h2>
              <p className="text-xs text-ink-secondary">
                Ranked by institutional tier and crop/stage relevance. Retrieval does not certify a
                claim — check the claim-level verification section above.
              </p>
              <ul className="space-y-2.5">
                {result.sources.map((src) => (
                  <li
                    key={src.url}
                    className="rounded-xl border border-surface-border bg-surface-card p-4 shadow-sm space-y-1.5"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      {isSafeUrl(src.url) ? (
                        <a
                          href={src.url.trim()}
                          target="_blank"
                          rel="noreferrer noopener"
                          className="inline-flex items-center gap-1.5 text-sm font-semibold text-brand-primary hover:underline"
                        >
                          [{src.index}] {src.title}
                          <ExternalLink className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                        </a>
                      ) : (
                        <span className="inline-flex items-center gap-1.5 text-sm font-semibold text-ink-primary">
                          [{src.index}] {src.title}
                        </span>
                      )}
                      <div className="flex flex-wrap items-center gap-1.5">
                        {src.region_label && (
                          <span className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${regionBadgeStyle(src.region_group)}`}>
                            {src.region_label}
                          </span>
                        )}
                        {src.source_tier && (
                          <span className="rounded-full border border-surface-border bg-surface-bg px-2.5 py-0.5 text-[10px] font-semibold text-ink-primary">
                            {src.source_tier}
                          </span>
                        )}
                      </div>
                    </div>
                    <p className="text-[11px] text-ink-secondary">
                      <span className="font-mono">{src.domain || src.source}</span>
                      {typeof src.relevance_score === "number" &&
                        ` · Relevance: ${Math.round(src.relevance_score * 100)}%`}
                      {src.supports_claims && src.supports_claims.length > 0
                        ? ` · Supports Claim(s): ${src.supports_claims.join(", ")}`
                        : " · No verified claim matched"}
                    </p>
                    <p className="text-xs leading-relaxed text-ink-secondary">{src.snippet}</p>
                    {src.region_note && (
                      <p className="text-[11px] text-ink-secondary/90">
                        Region note: {src.region_note}
                      </p>
                    )}
                    {src.relevance_factors && src.relevance_factors.length > 0 && (
                      <p className="text-[11px] text-ink-secondary/80">
                        Relevance details: {src.relevance_factors.join(" · ")}
                      </p>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}

          {result.rejected_sources && result.rejected_sources.length > 0 && (
            <details className="rounded-xl border border-surface-border bg-surface-card p-4 text-xs">
              <summary className="cursor-pointer font-semibold text-ink-secondary hover:text-ink-primary">
                Excluded / Low-Relevance Sources ({result.rejected_sources.length})
              </summary>
              <ul className="mt-3 space-y-2 border-t border-surface-border pt-3">
                {result.rejected_sources.map((rej) => (
                  <li key={rej.url} className="space-y-0.5">
                    {isSafeUrl(rej.url) ? (
                      <a
                        href={rej.url.trim()}
                        target="_blank"
                        rel="noreferrer noopener"
                        className="font-medium text-ink-primary hover:underline"
                      >
                        {rej.title} ({rej.domain})
                      </a>
                    ) : (
                      <span className="font-medium text-ink-primary">
                        {rej.title} ({rej.domain})
                      </span>
                    )}
                    <p className="text-[11px] text-ink-secondary">
                      {rej.source_tier} — {rej.rejection_reason}
                    </p>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </div>
      ) : (
        <EmptyState
          icon={Sprout}
          title="Ask for grounded farming guidance"
          description="Responses combine live weather (when a city is provided and configured), web research citations, and bilingual explanations — without fabricated dosages or recommendations."
        />
      )}
        </>
      )}
    </div>
  );
}
