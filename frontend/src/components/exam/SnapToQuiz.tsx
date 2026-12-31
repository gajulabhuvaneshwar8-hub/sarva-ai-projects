import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import {
  Camera,
  Check,
  Copy,
  Loader2,
  RotateCcw,
  Sparkles,
  Trash2,
  Upload,
} from "lucide-react";
import { useAuth } from "../../contexts/AuthContext";
import { usePreferences } from "../../contexts/PreferencesContext";
import { analyzeImageApi, fetchVisionStatus } from "../../services/api";
import type { VisionAnalyzeResponse, VisionStatusResponse } from "../../types/api";
import { LanguageSelector } from "../common/LanguageSelector";
import { StructuredMarkdown } from "../common/StructuredMarkdown";
import { ErrorState, LoadingSkeleton, StatusBanner } from "../common/StateViews";
import { CameraCapture } from "../vision/CameraCapture";

export type SnapQuizMode = "mcqs" | "flashcards" | "summary";

const ALLOWED_EXTENSIONS = [".png", ".jpg", ".jpeg", ".webp"];
const ALLOWED_MIME_TYPES = new Set(["image/png", "image/jpeg", "image/jpg", "image/webp"]);
const DEFAULT_MAX_SIZE_MB = 10;

const OUTPUT_MODE_OPTIONS: Array<{
  id: SnapQuizMode;
  label: string;
  description: string;
}> = [
  {
    id: "mcqs",
    label: "MCQs",
    description: "4-option questions with marked answers & 1-line explanations.",
  },
  {
    id: "flashcards",
    label: "Flashcards",
    description: "Concise Front (Term/Question) & Back (Answer) study cards.",
  },
  {
    id: "summary",
    label: "Quick Summary",
    description: "Topic title, key bullet takeaways, and important formulas.",
  },
];

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function buildSnapToQuizPrompt(mode: SnapQuizMode, count: 5 | 10): string {
  if (mode === "flashcards") {
    return [
      `Read the uploaded notes or textbook page and generate exactly ${count} concise study flashcards based strictly on the visible content.`,
      "Format each card clearly as:",
      "- **Card N**",
      "  - **Front:** <Question or key term>",
      "  - **Back:** <Clear, concise answer or definition>",
      "If any part of the page is blurry or unreadable, note that honestly instead of inventing facts.",
    ].join("\n");
  }
  if (mode === "summary") {
    return [
      "Read the uploaded notes or textbook page and create a concise Quick Summary based strictly on the visible content.",
      "Include:",
      "1. **Topic Title**",
      "2. **Key Takeaways** (clear bullet points)",
      "3. **Important Formulas & Definitions** (preserve formulas and technical terms verbatim; omit if none appear).",
      "If any part of the page is blurry or unreadable, note that honestly instead of inventing facts.",
    ].join("\n");
  }
  return [
    `Read the uploaded notes or textbook page and generate exactly ${count} multiple-choice questions (MCQs) based strictly on the visible content.`,
    "For each question include:",
    "- Numbered question stem",
    "- Four options labeled A, B, C, D",
    "- **Correct Answer:** <A/B/C/D>",
    "- **Explanation:** <brief 1-line explanation>",
    "If any part of the page is blurry or unreadable, note that honestly instead of inventing facts.",
  ].join("\n");
}

export function SnapToQuiz() {
  const { accessToken } = useAuth();
  const { language, setLanguage } = usePreferences();

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [visionStatus, setVisionStatus] = useState<VisionStatusResponse | null>(null);
  const [outputMode, setOutputMode] = useState<SnapQuizMode>("mcqs");
  const [questionCount, setQuestionCount] = useState<5 | 10>(5);
  const [file, setFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [cameraOpen, setCameraOpen] = useState(false);
  const [result, setResult] = useState<VisionAnalyzeResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [apiError, setApiError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    fetchVisionStatus()
      .then(setVisionStatus)
      .catch(() => setVisionStatus(null));
  }, []);

  useEffect(() => {
    return () => {
      if (previewUrl) {
        URL.revokeObjectURL(previewUrl);
      }
    };
  }, [previewUrl]);

  const maxSizeMb = visionStatus?.max_image_size_mb ?? DEFAULT_MAX_SIZE_MB;
  const maxBytes = maxSizeMb * 1024 * 1024;

  const applySelectedFile = (selected: File) => {
    setValidationError(null);
    setApiError(null);
    setResult(null);
    setFile(selected);
    setPreviewUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return URL.createObjectURL(selected);
    });
  };

  const handleClear = () => {
    setCameraOpen(false);
    setFile(null);
    setPreviewUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return null;
    });
    setValidationError(null);
    setApiError(null);
    setResult(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  };

  const handleCameraCapture = (captured: File) => {
    applySelectedFile(captured);
    setCameraOpen(false);
  };

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    const selected = event.target.files?.[0];
    if (!selected) return;

    const lowerName = selected.name.toLowerCase();
    const hasAllowedExt = ALLOWED_EXTENSIONS.some((ext) => lowerName.endsWith(ext));
    const hasAllowedMime =
      !selected.type || ALLOWED_MIME_TYPES.has(selected.type.toLowerCase());

    if (!hasAllowedExt || !hasAllowedMime) {
      handleClear();
      setValidationError(
        `Unsupported image format. Please select a ${ALLOWED_EXTENSIONS.join(", ")} photo.`
      );
      return;
    }

    if (selected.size === 0) {
      handleClear();
      setValidationError("The selected image file is empty.");
      return;
    }

    if (selected.size > maxBytes) {
      handleClear();
      setValidationError(`Photo exceeds the maximum allowed size of ${maxSizeMb} MB.`);
      return;
    }

    applySelectedFile(selected);
  };

  const runGenerate = async () => {
    if (!file) {
      setValidationError("Please capture or upload a notes/textbook photo first.");
      return;
    }
    if (!accessToken) {
      setApiError("Please sign in to generate quizzes and flashcards from photos.");
      return;
    }

    setValidationError(null);
    setApiError(null);
    setLoading(true);
    try {
      const data = await analyzeImageApi(accessToken, {
        file,
        mode: "analyze",
        language_preference: language,
        prompt: buildSnapToQuizPrompt(outputMode, questionCount),
      });
      setResult(data);
    } catch (err) {
      setResult(null);
      setApiError(
        err instanceof Error
          ? err.message
          : "Snap-to-Quiz generation failed. Please try again."
      );
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    void runGenerate();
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
    <div className="space-y-5">
      {visionStatus && !visionStatus.configured && (
        <StatusBanner
          tone="warning"
          title="Vision generator not configured"
          description={
            visionStatus.missing_env_vars.length > 0
              ? `Configure ${visionStatus.missing_env_vars.join(", ")} in backend/.env to generate quizzes and flashcards from photos.`
              : "Photo-to-quiz generation is not currently configured on the server."
          }
        />
      )}

      <form
        onSubmit={handleSubmit}
        className="space-y-5 rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-ink-primary">
              Snap-to-Quiz &amp; Flashcards
            </h2>
            <p className="text-xs text-ink-secondary">
              Snap or upload a textbook page, whiteboard, or handwritten notes to turn them into MCQs, flashcards, or a quick summary.
            </p>
          </div>
          <LanguageSelector value={language} onChange={setLanguage} size="sm" />
        </div>

        <div className="grid gap-5 lg:grid-cols-[1.15fr_1fr]">
          <div className="space-y-3">
            <label
              htmlFor="snap-quiz-file-input"
              className="block text-xs font-semibold uppercase tracking-wider text-ink-secondary"
            >
              Upload Notes / Textbook Photo (PNG, JPG, JPEG, WebP · max {maxSizeMb} MB)
            </label>

            {cameraOpen ? (
              <CameraCapture
                maxBytes={maxBytes}
                maxSizeMb={maxSizeMb}
                autoStart
                disabled={loading}
                onCapture={handleCameraCapture}
                onClose={() => setCameraOpen(false)}
              />
            ) : previewUrl && file ? (
              <div className="space-y-3 rounded-xl border border-surface-border bg-surface-bg p-3">
                <img
                  src={previewUrl}
                  alt={`Selected notes preview: ${file.name}`}
                  className="max-h-72 w-full rounded-lg bg-slate-950/5 object-contain"
                />
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-secondary">
                  <span className="truncate font-medium text-ink-primary">
                    {file.name} ({formatBytes(file.size)})
                  </span>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setCameraOpen(true)}
                      className="inline-flex items-center gap-1 rounded-lg border border-surface-border px-2.5 py-1.5 text-xs font-medium text-brand-primary transition-colors hover:bg-brand-soft"
                    >
                      <Camera className="h-3.5 w-3.5" aria-hidden="true" />
                      Retake / Change Photo
                    </button>
                    <button
                      type="button"
                      onClick={handleClear}
                      className="inline-flex items-center gap-1 rounded-lg border border-surface-border px-2.5 py-1.5 text-xs font-medium text-red-600 transition-colors hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-950/30"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      Clear
                    </button>
                  </div>
                </div>
              </div>
            ) : (
              <div className="space-y-2.5">
                <label
                  htmlFor="snap-quiz-file-input"
                  className="flex min-h-[180px] cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed border-surface-border bg-surface-bg p-6 text-center transition-colors hover:border-brand-primary hover:bg-brand-soft/40"
                >
                  <Upload className="h-7 w-7 text-brand-primary" aria-hidden="true" />
                  <p className="text-sm font-medium text-ink-primary">
                    Click to upload notes or textbook page
                  </p>
                  <p className="text-xs text-ink-secondary">
                    PNG, JPG, JPEG, WebP · Processed securely in memory
                  </p>
                </label>
                <button
                  type="button"
                  disabled={loading}
                  onClick={() => setCameraOpen(true)}
                  className="inline-flex w-full items-center justify-center gap-2 rounded-xl border border-brand-primary bg-brand-soft px-4 py-2.5 text-sm font-semibold text-brand-primary transition-colors hover:bg-brand-primary hover:text-white disabled:opacity-60"
                >
                  <Camera className="h-4 w-4" aria-hidden="true" />
                  Use Camera
                </button>
              </div>
            )}

            <input
              ref={fileInputRef}
              id="snap-quiz-file-input"
              type="file"
              accept=".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp"
              onChange={handleFileChange}
              className="visually-hidden"
            />
          </div>

          <div className="space-y-4">
            <fieldset>
              <legend className="mb-2 text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                Output Mode
              </legend>
              <div className="grid gap-2">
                {OUTPUT_MODE_OPTIONS.map((option) => {
                  const selected = outputMode === option.id;
                  return (
                    <button
                      key={option.id}
                      type="button"
                      aria-pressed={selected}
                      onClick={() => setOutputMode(option.id)}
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

            {outputMode !== "summary" && (
              <fieldset>
                <legend className="mb-2 text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                  Question Count
                </legend>
                <div className="flex gap-2">
                  {([5, 10] as const).map((cnt) => {
                    const selected = questionCount === cnt;
                    return (
                      <button
                        key={cnt}
                        type="button"
                        aria-pressed={selected}
                        onClick={() => setQuestionCount(cnt)}
                        className={`rounded-xl border px-4 py-2 text-xs font-semibold transition-colors ${
                          selected
                            ? "border-brand-primary bg-brand-soft text-brand-primary"
                            : "border-surface-border bg-surface-bg text-ink-secondary hover:text-ink-primary"
                        }`}
                      >
                        {cnt} {outputMode === "flashcards" ? "Cards" : "Questions"}
                      </button>
                    );
                  })}
                </div>
              </fieldset>
            )}
          </div>
        </div>

        {validationError && (
          <p role="alert" className="text-xs font-medium text-red-600 dark:text-red-400">
            {validationError}
          </p>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="submit"
            disabled={loading || !file}
            className="inline-flex h-10 items-center gap-2 rounded-xl bg-brand-primary px-5 text-sm font-semibold text-white transition-colors hover:bg-brand-hover disabled:cursor-not-allowed disabled:opacity-50"
          >
            {loading ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                Generating…
              </>
            ) : (
              <>
                <Sparkles className="h-4 w-4" aria-hidden="true" />
                Generate
              </>
            )}
          </button>

          {(file || result) && !loading && (
            <button
              type="button"
              onClick={handleClear}
              className="inline-flex h-10 items-center gap-1.5 rounded-xl border border-surface-border px-3.5 text-sm font-medium text-ink-secondary transition-colors hover:text-ink-primary"
            >
              <RotateCcw className="h-4 w-4" aria-hidden="true" />
              Clear
            </button>
          )}
        </div>
      </form>

      {apiError && (
        <ErrorState
          title="Snap-to-Quiz generation failed"
          message={apiError}
          onRetry={file ? () => void runGenerate() : undefined}
        />
      )}

      {loading && <LoadingSkeleton lines={5} />}

      {!loading && result && (
        <section className="space-y-4 rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-surface-border pb-3">
            <div className="space-y-0.5">
              <h2 className="text-sm font-semibold text-ink-primary">
                {OUTPUT_MODE_OPTIONS.find((m) => m.id === outputMode)?.label ?? "Generated"} Output
              </h2>
              <p className="text-xs text-ink-secondary">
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
            <div lang="te" className="rounded-xl border border-surface-border bg-surface-bg p-4">
              <h3 lang="en" className="mb-2 text-xs font-semibold uppercase tracking-wider text-brand-primary">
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
              <StructuredMarkdown content={result.sections.additional} compact />
            </div>
          )}

          {showFallback && (
            <div className="rounded-xl border border-surface-border bg-surface-bg p-4">
              <StructuredMarkdown content={result.plain_text} />
            </div>
          )}
        </section>
      )}
    </div>
  );
}
