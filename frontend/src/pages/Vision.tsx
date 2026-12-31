import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import {
  Camera,
  Check,
  Copy,
  Eye,
  Image as ImageIcon,
  Loader2,
  RotateCcw,
  Sparkles,
  Trash2,
  Upload,
} from "lucide-react";
import { useAuth } from "../contexts/AuthContext";
import { usePreferences } from "../contexts/PreferencesContext";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import { analyzeImageApi, fetchVisionStatus } from "../services/api";
import type {
  VisionAnalyzeResponse,
  VisionMode,
  VisionStatusResponse,
} from "../types/api";
import { ModuleHeader } from "../components/common/ModuleHeader";
import { LanguageSelector } from "../components/common/LanguageSelector";
import { StructuredMarkdown } from "../components/common/StructuredMarkdown";
import { CameraCapture } from "../components/vision/CameraCapture";
import {
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  StatusBanner,
} from "../components/common/StateViews";

const ALLOWED_EXTENSIONS = [".png", ".jpg", ".jpeg", ".webp"];
const ALLOWED_MIME_TYPES = new Set(["image/png", "image/jpeg", "image/jpg", "image/webp"]);
const DEFAULT_MAX_SIZE_MB = 10;

const VISION_MODE_OPTIONS: Array<{
  id: VisionMode;
  label: string;
  description: string;
}> = [
  {
    id: "describe",
    label: "General Description",
    description: "Clear summary of subjects, setting, and visual details.",
  },
  {
    id: "ocr",
    label: "OCR / Text Extraction",
    description: "Transcribe visible printed or handwritten text accurately.",
  },
  {
    id: "study_notes",
    label: "Study Notes & Diagrams",
    description: "Explain diagrams, charts, formulas, and textbook pages.",
  },
  {
    id: "analyze",
    label: "Custom Analysis",
    description: "Ask a focused question about the uploaded image.",
  },
];

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export default function Vision() {
  useDocumentTitle("Vision Assistant");
  const { accessToken } = useAuth();
  const { language, setLanguage } = usePreferences();

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [status, setStatus] = useState<VisionStatusResponse | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [cameraOpen, setCameraOpen] = useState(false);
  const [mode, setMode] = useState<VisionMode>("describe");
  const [prompt, setPrompt] = useState("");
  const [result, setResult] = useState<VisionAnalyzeResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [apiError, setApiError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    fetchVisionStatus()
      .then(setStatus)
      .catch(() => setStatus(null));
  }, []);

  useEffect(() => {
    return () => {
      if (previewUrl) {
        URL.revokeObjectURL(previewUrl);
      }
    };
  }, [previewUrl]);

  const maxSizeMb = status?.max_image_size_mb ?? DEFAULT_MAX_SIZE_MB;
  const maxBytes = maxSizeMb * 1024 * 1024;

  const clearSelection = () => {
    setFile(null);
    setPreviewUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return null;
    });
    setValidationError(null);
    setResult(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  };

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

  const handleCameraCapture = (captured: File) => {
    applySelectedFile(captured);
    setCameraOpen(false);
    // Suggest Study Notes & Diagrams for snapped textbook pages/whiteboards without overriding explicit modes.
    setMode((prev) => (prev === "describe" ? "study_notes" : prev));
  };

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    const selected = event.target.files?.[0];
    if (!selected) return;

    const lowerName = selected.name.toLowerCase();
    const hasAllowedExt = ALLOWED_EXTENSIONS.some((ext) => lowerName.endsWith(ext));
    const hasAllowedMime =
      !selected.type || ALLOWED_MIME_TYPES.has(selected.type.toLowerCase());

    if (!hasAllowedExt || !hasAllowedMime) {
      clearSelection();
      setValidationError(
        `Unsupported image format. Please select a ${ALLOWED_EXTENSIONS.join(", ")} file.`
      );
      return;
    }

    if (selected.size === 0) {
      clearSelection();
      setValidationError("The selected image file is empty.");
      return;
    }

    if (selected.size > maxBytes) {
      clearSelection();
      setValidationError(`Image exceeds the maximum allowed size of ${maxSizeMb} MB.`);
      return;
    }

    applySelectedFile(selected);
  };

  const runAnalyze = async () => {
    if (!file) {
      setValidationError("Please upload an image before running analysis.");
      return;
    }
    if (!accessToken) {
      setApiError("Please sign in to analyze images.");
      return;
    }

    setValidationError(null);
    setApiError(null);
    setLoading(true);
    try {
      const data = await analyzeImageApi(accessToken, {
        file,
        mode,
        language_preference: language,
        prompt: prompt.trim() || undefined,
      });
      setResult(data);
    } catch (err) {
      setResult(null);
      setApiError(
        err instanceof Error ? err.message : "Image analysis failed. Please try again."
      );
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    void runAnalyze();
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
        icon={Eye}
        title="Vision Assistant"
        teluguTitle="చిత్రాల విశ్లేషణ"
        badge={status?.configured ? `Live · ${status.provider}` : "Setup required"}
        subtitle="Upload an image in memory for descriptions, OCR text extraction, or diagram study notes in English and Telugu."
      />

      {status && !status.configured && (
        <StatusBanner
          tone="warning"
          title="Vision provider not configured"
          description={
            status.missing_env_vars.length > 0
              ? `Configure ${status.missing_env_vars.join(", ")} in backend/.env to enable live image analysis. Images are processed in memory and never stored permanently.`
              : "Vision analysis is not currently configured on the server. Images are processed in memory and never stored permanently."
          }
        />
      )}

      <form
        onSubmit={handleSubmit}
        className="space-y-5 rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm"
      >
        <div className="grid gap-5 lg:grid-cols-[1.1fr_1fr]">
          <div className="space-y-3">
            <label
              htmlFor="vision-file-input"
              className="block text-xs font-semibold uppercase tracking-wider text-ink-secondary"
            >
              Image Upload (PNG, JPG, JPEG, WebP · max {maxSizeMb} MB)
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
              <div className="relative overflow-hidden rounded-xl border border-surface-border bg-surface-bg p-3">
                <img
                  src={previewUrl}
                  alt={`Preview of ${file.name}`}
                  className="max-h-72 w-full rounded-lg object-contain bg-slate-950/5"
                />
                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-ink-secondary">
                  <span className="truncate font-medium text-ink-primary">
                    {file.name} ({formatBytes(file.size)})
                  </span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setCameraOpen(true)}
                      className="inline-flex items-center gap-1 rounded-lg border border-surface-border px-2.5 py-1.5 text-xs font-medium text-brand-primary transition-colors hover:bg-brand-soft"
                    >
                      <Camera className="h-3.5 w-3.5" aria-hidden="true" />
                      Use Camera
                    </button>
                    <button
                      type="button"
                      onClick={clearSelection}
                      className="inline-flex items-center gap-1 rounded-lg border border-surface-border px-2.5 py-1.5 text-xs font-medium text-red-600 transition-colors hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-950/30"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      Remove
                    </button>
                  </div>
                </div>
              </div>
            ) : (
              <div className="space-y-2.5">
                <label
                  htmlFor="vision-file-input"
                  className="flex min-h-[180px] cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed border-surface-border bg-surface-bg p-6 text-center transition-colors hover:border-brand-primary hover:bg-brand-soft/40"
                >
                  <Upload className="h-7 w-7 text-brand-primary" aria-hidden="true" />
                  <p className="text-sm font-medium text-ink-primary">
                    Click to choose an image
                  </p>
                  <p className="text-xs text-ink-secondary">
                    Supported: PNG, JPG, JPEG, WebP · Processed securely in memory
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
              id="vision-file-input"
              type="file"
              accept=".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp"
              onChange={handleFileChange}
              className="visually-hidden"
            />
          </div>

          <div className="space-y-4">
            <fieldset>
              <legend className="mb-2 text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                Analysis Mode
              </legend>
              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-1">
                {VISION_MODE_OPTIONS.map((option) => {
                  const selected = mode === option.id;
                  return (
                    <button
                      key={option.id}
                      type="button"
                      aria-pressed={selected}
                      onClick={() => setMode(option.id)}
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

            <div>
              <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                Output Language
              </span>
              <LanguageSelector value={language} onChange={setLanguage} />
            </div>
          </div>
        </div>

        <div>
          <label
            htmlFor="vision-prompt"
            className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-ink-secondary"
          >
            Optional Question / Focus Prompt
          </label>
          <textarea
            id="vision-prompt"
            rows={2}
            maxLength={2000}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder={
              mode === "ocr"
                ? "Optional: e.g., Focus only on the table or mathematical formulas…"
                : mode === "study_notes"
                  ? "Optional: e.g., Explain this diagram like a 5-mark BTech exam answer…"
                  : "Optional: Ask a specific question about this image…"
            }
            className="w-full rounded-xl border border-surface-border bg-surface-bg px-3.5 py-2.5 text-sm text-ink-primary placeholder:text-ink-secondary"
          />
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
            className="inline-flex items-center gap-2 rounded-xl bg-brand-primary px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-brand-hover disabled:cursor-not-allowed disabled:opacity-60"
          >
            {loading ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                Analyzing image…
              </>
            ) : (
              <>
                <Sparkles className="h-4 w-4" aria-hidden="true" />
                Analyze Image
              </>
            )}
          </button>

          {(file || prompt || result) && !loading && (
            <button
              type="button"
              onClick={() => {
                clearSelection();
                setPrompt("");
                setApiError(null);
              }}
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
          title="Vision analysis failed"
          message={apiError}
          onRetry={file ? () => void runAnalyze() : undefined}
        />
      )}

      {loading && <LoadingSkeleton lines={5} />}

      {!loading && !apiError && !result && (
        <EmptyState
          icon={ImageIcon}
          title="Upload an image to begin"
          description="Select a screenshot, handwritten note, diagram, or photo above to extract text or generate bilingual explanations."
        />
      )}

      {!loading && result && (
        <section className="space-y-4 rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-surface-border pb-3">
            <div className="space-y-0.5">
              <h2 className="text-sm font-semibold text-ink-primary">
                Analysis Result
              </h2>
              <p className="text-xs text-ink-secondary">
                {VISION_MODE_OPTIONS.find((m) => m.id === result.mode)?.label ?? result.mode} ·{" "}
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
        </section>
      )}
    </div>
  );
}
