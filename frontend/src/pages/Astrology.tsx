import { useEffect, useState, type FormEvent } from "react";
import {
  Check,
  Copy,
  Loader2,
  RotateCcw,
  Sparkles,
  Stars,
} from "lucide-react";
import { useAuth } from "../contexts/AuthContext";
import { usePreferences } from "../contexts/PreferencesContext";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import {
  fetchAstrologyStatus,
  generateAstrologyReadingApi,
} from "../services/api";
import type {
  AstrologyMode,
  AstrologyReadingResponse,
  AstrologyStatusResponse,
  ZodiacSignInfo,
} from "../types/api";
import { ModuleHeader } from "../components/common/ModuleHeader";
import { LanguageSelector } from "../components/common/LanguageSelector";
import { StructuredMarkdown } from "../components/common/StructuredMarkdown";
import {
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  StatusBanner,
} from "../components/common/StateViews";

const FALLBACK_SIGNS: ZodiacSignInfo[] = [
  { id: "aries", english: "Aries", vedic: "Mesha", telugu: "మేషం" },
  { id: "taurus", english: "Taurus", vedic: "Vrishabha", telugu: "వృషభం" },
  { id: "gemini", english: "Gemini", vedic: "Mithuna", telugu: "మిథునం" },
  { id: "cancer", english: "Cancer", vedic: "Karka", telugu: "కర్కాటకం" },
  { id: "leo", english: "Leo", vedic: "Simha", telugu: "సింహం" },
  { id: "virgo", english: "Virgo", vedic: "Kanya", telugu: "కన్య" },
  { id: "libra", english: "Libra", vedic: "Tula", telugu: "తుల" },
  { id: "scorpio", english: "Scorpio", vedic: "Vrishchika", telugu: "వృశ్చికం" },
  { id: "sagittarius", english: "Sagittarius", vedic: "Dhanu", telugu: "ధనుస్సు" },
  { id: "capricorn", english: "Capricorn", vedic: "Makara", telugu: "మకరం" },
  { id: "aquarius", english: "Aquarius", vedic: "Kumbha", telugu: "కుంభం" },
  { id: "pisces", english: "Pisces", vedic: "Meena", telugu: "మీనం" },
];

const ASTROLOGY_MODE_OPTIONS: Array<{
  id: AstrologyMode;
  label: string;
  description: string;
}> = [
  {
    id: "daily_horoscope",
    label: "Daily Horoscope",
    description: "Reflective daily overview for your zodiac / Rashi sign.",
  },
  {
    id: "birth_chart",
    label: "Birth Chart / Kundali",
    description: "Educational overview from date, optional time, and place of birth.",
  },
  {
    id: "compatibility",
    label: "Compatibility",
    description: "Traditional strengths and communication themes between two signs.",
  },
  {
    id: "ask",
    label: "Ask Astrology",
    description: "Ask about Rashi, Nakshatra, Panchangam, Grahas, or Vedic concepts.",
  },
];

function formatSignOption(sign: ZodiacSignInfo): string {
  return `${sign.english} · ${sign.vedic} (${sign.telugu})`;
}

export default function Astrology() {
  useDocumentTitle("Astrology");
  const { accessToken } = useAuth();
  const { language, setLanguage } = usePreferences();

  const [status, setStatus] = useState<AstrologyStatusResponse | null>(null);
  const [mode, setMode] = useState<AstrologyMode>("daily_horoscope");
  const [sign, setSign] = useState("aries");
  const [partnerSign, setPartnerSign] = useState("leo");
  const [name, setName] = useState("");
  const [birthDate, setBirthDate] = useState("");
  const [birthTime, setBirthTime] = useState("");
  const [birthPlace, setBirthPlace] = useState("");
  const [question, setQuestion] = useState("");

  const [result, setResult] = useState<AstrologyReadingResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [apiError, setApiError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    fetchAstrologyStatus()
      .then(setStatus)
      .catch(() => setStatus(null));
  }, []);

  const signs =
    status?.zodiac_signs && status.zodiac_signs.length > 0
      ? status.zodiac_signs
      : FALLBACK_SIGNS;

  const handleModeChange = (next: AstrologyMode) => {
    setMode(next);
    setValidationError(null);
    setApiError(null);
  };

  const runReading = async () => {
    if (mode === "birth_chart" && !birthDate.trim()) {
      setValidationError("Please enter a date of birth for the Kundali overview.");
      return;
    }
    if (mode === "ask" && question.trim().length < 3) {
      setValidationError("Please enter a question of at least 3 characters.");
      return;
    }
    if (!accessToken) {
      setApiError("Please sign in to generate astrology readings.");
      return;
    }

    setValidationError(null);
    setApiError(null);
    setLoading(true);
    try {
      const data = await generateAstrologyReadingApi(accessToken, {
        mode,
        language_preference: language,
        sign: mode === "daily_horoscope" || mode === "compatibility" ? sign : null,
        partner_sign: mode === "compatibility" ? partnerSign : null,
        name: mode === "birth_chart" && name.trim() ? name.trim() : null,
        birth_date: mode === "birth_chart" ? birthDate.trim() : null,
        birth_time: mode === "birth_chart" && birthTime.trim() ? birthTime.trim() : null,
        birth_place: mode === "birth_chart" && birthPlace.trim() ? birthPlace.trim() : null,
        question: mode === "ask" ? question.trim() : null,
      });
      setResult(data);
    } catch (err) {
      setResult(null);
      setApiError(
        err instanceof Error
          ? err.message
          : "Unable to generate astrology reading. Please try again."
      );
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    void runReading();
  };

  const handleReset = () => {
    setName("");
    setBirthDate("");
    setBirthTime("");
    setBirthPlace("");
    setQuestion("");
    setResult(null);
    setValidationError(null);
    setApiError(null);
  };

  const handleCopy = () => {
    if (!result || !navigator.clipboard) return;
    const parts: string[] = [];
    if (result.sections.english) parts.push(`SIMPLE ENGLISH\n${result.sections.english}`);
    if (result.sections.telugu) parts.push(`SIMPLE TELUGU\n${result.sections.telugu}`);
    if (result.sections.additional) {
      parts.push(`ADDITIONAL INFORMATION\n${result.sections.additional}`);
    }
    const text = parts.length > 0 ? parts.join("\n\n") : result.plain_text;
    void navigator.clipboard.writeText(text);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1800);
  };

  const activeLang = result?.language_preference ?? language;
  const showEnglish =
    Boolean(result?.sections.english) && (activeLang === "both" || activeLang === "en");
  const showTelugu =
    Boolean(result?.sections.telugu) && (activeLang === "both" || activeLang === "te");
  const showAdditional = Boolean(result?.sections.additional);
  const showFallback = Boolean(result && !showEnglish && !showTelugu && result.plain_text);

  return (
    <div className="space-y-6 pb-8">
      <ModuleHeader
        icon={Stars}
        title="Astrology Assistant"
        teluguTitle="సాంప్రదాయ జ్యోతిష్యం"
        badge={status?.configured ? `Live · ${status.provider}` : "Setup required"}
        subtitle="Explore traditional Rashi reflections, Kundali concepts, sign compatibility, and Vedic astrology Q&A in English and Telugu."
      />

      <StatusBanner
        tone="info"
        title="Traditional belief disclaimer"
        description="Astrology is a traditional belief system shared for cultural, educational, and reflective purposes only. It is not scientifically proven predictive knowledge and does not replace medical, legal, or financial advice. Birth details are processed in memory and not stored permanently."
      />

      {status && !status.configured && (
        <StatusBanner
          tone="warning"
          title="Astrology provider not configured"
          description={
            status.missing_env_vars.length > 0
              ? `Configure ${status.missing_env_vars.join(", ")} in backend/.env to enable live astrology readings.`
              : "Astrology readings are not currently configured on the server."
          }
        />
      )}

      <form
        onSubmit={handleSubmit}
        className="space-y-5 rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm"
      >
        <fieldset>
          <legend className="mb-2 text-xs font-semibold uppercase tracking-wider text-ink-secondary">
            Reading Mode
          </legend>
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
            {ASTROLOGY_MODE_OPTIONS.map((option) => {
              const selected = mode === option.id;
              return (
                <button
                  key={option.id}
                  type="button"
                  aria-pressed={selected}
                  onClick={() => handleModeChange(option.id)}
                  className={`rounded-xl border px-3.5 py-2.5 text-left transition-colors ${
                    selected
                      ? "border-brand-primary bg-brand-soft text-brand-primary"
                      : "border-surface-border bg-surface-bg text-ink-secondary hover:text-ink-primary"
                  }`}
                >
                  <div className="text-xs font-semibold">{option.label}</div>
                  <div className="mt-0.5 text-[11px] opacity-85">
                    {option.description}
                  </div>
                </button>
              );
            })}
          </div>
        </fieldset>

        {(mode === "daily_horoscope" || mode === "compatibility") && (
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label
                htmlFor="astrology-sign"
                className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-ink-secondary"
              >
                {mode === "compatibility" ? "First Sign (Rashi)" : "Zodiac Sign (Rashi)"}
              </label>
              <select
                id="astrology-sign"
                value={sign}
                onChange={(e) => setSign(e.target.value)}
                className="w-full rounded-xl border border-surface-border bg-surface-bg px-3.5 py-2.5 text-sm text-ink-primary"
              >
                {signs.map((s) => (
                  <option key={s.id} value={s.id}>
                    {formatSignOption(s)}
                  </option>
                ))}
              </select>
            </div>

            {mode === "compatibility" && (
              <div>
                <label
                  htmlFor="astrology-partner-sign"
                  className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-ink-secondary"
                >
                  Second Sign (Rashi)
                </label>
                <select
                  id="astrology-partner-sign"
                  value={partnerSign}
                  onChange={(e) => setPartnerSign(e.target.value)}
                  className="w-full rounded-xl border border-surface-border bg-surface-bg px-3.5 py-2.5 text-sm text-ink-primary"
                >
                  {signs.map((s) => (
                    <option key={s.id} value={s.id}>
                      {formatSignOption(s)}
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>
        )}

        {mode === "birth_chart" && (
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label
                htmlFor="astrology-name"
                className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-ink-secondary"
              >
                Name (Optional)
              </label>
              <input
                id="astrology-name"
                type="text"
                maxLength={80}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Optional display name"
                className="w-full rounded-xl border border-surface-border bg-surface-bg px-3.5 py-2.5 text-sm text-ink-primary placeholder:text-ink-secondary"
              />
            </div>

            <div>
              <label
                htmlFor="astrology-dob"
                className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-ink-secondary"
              >
                Date of Birth *
              </label>
              <input
                id="astrology-dob"
                type="date"
                value={birthDate}
                onChange={(e) => setBirthDate(e.target.value)}
                className="w-full rounded-xl border border-surface-border bg-surface-bg px-3.5 py-2.5 text-sm text-ink-primary"
              />
            </div>

            <div>
              <label
                htmlFor="astrology-time"
                className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-ink-secondary"
              >
                Time of Birth (Optional)
              </label>
              <input
                id="astrology-time"
                type="time"
                value={birthTime}
                onChange={(e) => setBirthTime(e.target.value)}
                className="w-full rounded-xl border border-surface-border bg-surface-bg px-3.5 py-2.5 text-sm text-ink-primary"
              />
            </div>

            <div>
              <label
                htmlFor="astrology-place"
                className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-ink-secondary"
              >
                Place of Birth (Optional)
              </label>
              <input
                id="astrology-place"
                type="text"
                maxLength={120}
                value={birthPlace}
                onChange={(e) => setBirthPlace(e.target.value)}
                placeholder="e.g., Hyderabad, Telangana"
                className="w-full rounded-xl border border-surface-border bg-surface-bg px-3.5 py-2.5 text-sm text-ink-primary placeholder:text-ink-secondary"
              />
            </div>
          </div>
        )}

        {mode === "ask" && (
          <div>
            <label
              htmlFor="astrology-question"
              className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-ink-secondary"
            >
              Your Astrology Question
            </label>
            <textarea
              id="astrology-question"
              rows={3}
              maxLength={1000}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="e.g., Explain the difference between Rashi and Nakshatra in Telugu and English…"
              className="w-full rounded-xl border border-surface-border bg-surface-bg px-3.5 py-2.5 text-sm text-ink-primary placeholder:text-ink-secondary"
            />
          </div>
        )}

        <div>
          <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-ink-secondary">
            Output Language
          </span>
          <LanguageSelector value={language} onChange={setLanguage} />
        </div>

        {validationError && (
          <p role="alert" className="text-xs font-medium text-red-600 dark:text-red-400">
            {validationError}
          </p>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="submit"
            disabled={loading}
            className="inline-flex items-center gap-2 rounded-xl bg-brand-primary px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-brand-hover disabled:cursor-not-allowed disabled:opacity-60"
          >
            {loading ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                Generating reading…
              </>
            ) : (
              <>
                <Sparkles className="h-4 w-4" aria-hidden="true" />
                Generate Reading
              </>
            )}
          </button>

          {(result || question || birthDate || name || birthPlace) && !loading && (
            <button
              type="button"
              onClick={handleReset}
              className="inline-flex items-center gap-1.5 rounded-xl border border-surface-border px-3.5 py-2.5 text-sm font-medium text-ink-secondary transition-colors hover:text-ink-primary"
            >
              <RotateCcw className="h-4 w-4" aria-hidden="true" />
              Reset
            </button>
          )}
        </div>
      </form>

      {apiError && (
        <ErrorState
          title="Astrology reading failed"
          message={apiError}
          onRetry={() => void runReading()}
        />
      )}

      {loading && <LoadingSkeleton lines={5} />}

      {!loading && !apiError && !result && (
        <EmptyState
          icon={Stars}
          title="Select a mode to begin"
          description="Choose a zodiac sign, birth chart overview, compatibility check, or ask about traditional Vedic concepts above."
        />
      )}

      {!loading && result && (
        <section className="space-y-4 rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-surface-border pb-3">
            <div className="space-y-0.5">
              <h2 className="text-sm font-semibold text-ink-primary">
                {result.subject_label}
              </h2>
              <p className="text-xs text-ink-secondary">
                {ASTROLOGY_MODE_OPTIONS.find((m) => m.id === result.mode)?.label ?? result.mode} ·{" "}
                {result.model} · {result.latency_ms} ms
              </p>
            </div>
            <button
              type="button"
              onClick={handleCopy}
              className="inline-flex items-center gap-1.5 rounded-lg border border-surface-border px-3 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:text-ink-primary"
            >
              {copied ? (
                <>
                  <Check className="h-3.5 w-3.5 text-emerald-600" aria-hidden="true" />
                  Copied
                </>
              ) : (
                <>
                  <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                  Copy
                </>
              )}
            </button>
          </div>

          {showEnglish && result.sections.english && (
            <div className="rounded-xl border border-surface-border bg-surface-bg p-4">
              <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-brand-primary">
                Simple English
              </h3>
              <StructuredMarkdown content={result.sections.english} />
            </div>
          )}

          {showTelugu && result.sections.telugu && (
            <div className="rounded-xl border border-surface-border bg-surface-bg p-4">
              <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-brand-primary">
                Simple Telugu · సరళమైన తెలుగు
              </h3>
              <StructuredMarkdown content={result.sections.telugu} />
            </div>
          )}

          {showAdditional && result.sections.additional && (
            <div className="rounded-xl border border-surface-border bg-surface-subtle p-4">
              <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                Additional Information
              </h3>
              <StructuredMarkdown content={result.sections.additional} />
            </div>
          )}

          {showFallback && (
            <div className="rounded-xl border border-surface-border bg-surface-bg p-4">
              <StructuredMarkdown content={result.plain_text} />
            </div>
          )}

          <p className="text-[11px] text-ink-secondary">{result.disclaimer}</p>
        </section>
      )}
    </div>
  );
}
