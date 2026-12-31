import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import {
  Camera,
  Check,
  Copy,
  Leaf,
  Loader2,
  RotateCcw,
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

const ALLOWED_EXTENSIONS = [".png", ".jpg", ".jpeg", ".webp"];
const ALLOWED_MIME_TYPES = new Set(["image/png", "image/jpeg", "image/jpg", "image/webp"]);
const DEFAULT_MAX_SIZE_MB = 10;

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function buildCropDiseasePrompt(cropName: string): string {
  const cleanCrop = cropName.trim();
  const cropLine = cleanCrop
    ? `User-specified crop: ${cleanCrop}.`
    : "Identify the crop from the leaf/plant image if clearly visible.";

  return [
    "Perform a visual crop leaf health screening for a farmer.",
    cropLine,
    "Structure your answer clearly with these 5 numbered headings:",
    "1. Identified crop & likely disease/pest (or healthy confirmation) — clearly state if this is visual screening rather than a lab diagnosis.",
    "2. Confidence level & visible symptoms — if the image is blurry, poorly lit, or ambiguous, say so honestly instead of guessing.",
    "3. Immediate organic/home remedy & cultural management steps (e.g., pruning infected leaves, airflow, sanitation, neem/bio-control concepts).",
    "4. General chemical treatment class & standard safety precautions — do NOT invent numerical pesticide dosages, dilution ratios, or spray volumes; direct the user to follow the registered product label and verify with a local agricultural officer or KVK.",
    "5. Prevention tips for the next crop cycle (resistant varieties, spacing, irrigation, crop rotation).",
  ].join("\n");
}

export function CropDiseaseScanner() {
  const { accessToken } = useAuth();
  const { language, setLanguage } = usePreferences();

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [visionStatus, setVisionStatus] = useState<VisionStatusResponse | null>(null);
  const [cropName, setCropName] = useState("");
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
        `Unsupported image format. Please select a ${ALLOWED_EXTENSIONS.join(", ")} leaf photo.`
      );
      return;
    }

    if (selected.size === 0) {
      handleClear();
      setValidationError("The selected leaf photo is empty.");
      return;
    }

    if (selected.size > maxBytes) {
      handleClear();
      setValidationError(`Leaf photo exceeds the maximum allowed size of ${maxSizeMb} MB.`);
      return;
    }

    applySelectedFile(selected);
  };

  const runScan = async () => {
    if (!file) {
      setValidationError("Please capture or upload a leaf photo before scanning.");
      return;
    }
    if (!accessToken) {
      setApiError("Please sign in to scan crop leaf photos.");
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
        prompt: buildCropDiseasePrompt(cropName),
      });
      setResult(data);
    } catch (err) {
      setResult(null);
      setApiError(
        err instanceof Error
          ? err.message
          : "Crop disease scan failed. Please try again."
      );
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    void runScan();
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
          title="Vision scanner not configured"
          description={
            visionStatus.missing_env_vars.length > 0
              ? `Configure ${visionStatus.missing_env_vars.join(", ")} in backend/.env to enable live leaf photo scanning.`
              : "Image scanning is not currently configured on the server."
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
              Crop Disease Scanner
            </h2>
            <p className="text-xs text-ink-secondary">
              Snap or upload a clear photo of an affected leaf for bilingual screening, organic remedies, and safe next steps.
            </p>
          </div>
          <LanguageSelector value={language} onChange={setLanguage} size="sm" />
        </div>

        <div className="grid gap-5 lg:grid-cols-[1.15fr_1fr]">
          <div className="space-y-3">
            <label
              htmlFor="crop-leaf-file-input"
              className="block text-xs font-semibold uppercase tracking-wider text-ink-secondary"
            >
              Upload Leaf Photo (PNG, JPG, JPEG, WebP · max {maxSizeMb} MB)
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
                  alt={`Selected leaf preview: ${file.name}`}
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
                  htmlFor="crop-leaf-file-input"
                  className="flex min-h-[180px] cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed border-surface-border bg-surface-bg p-6 text-center transition-colors hover:border-brand-primary hover:bg-brand-soft/40"
                >
                  <Upload className="h-7 w-7 text-brand-primary" aria-hidden="true" />
                  <p className="text-sm font-medium text-ink-primary">
                    Click to upload a leaf photo
                  </p>
                  <p className="text-xs text-ink-secondary">
                    Use natural light and hold the camera steady on affected spots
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
              id="crop-leaf-file-input"
              type="file"
              accept=".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp"
              onChange={handleFileChange}
              className="visually-hidden"
            />
          </div>

          <div className="space-y-4">
            <div>
              <label
                htmlFor="scanner-crop-name"
                className="block text-xs font-semibold uppercase tracking-wider text-ink-secondary"
              >
                Crop Name (optional)
              </label>
              <input
                id="scanner-crop-name"
                type="text"
                maxLength={80}
                value={cropName}
                onChange={(e) => setCropName(e.target.value)}
                placeholder="e.g., Rice, Cotton, Chilli, Tomato"
                className="mt-1.5 h-10 w-full rounded-lg border border-surface-border bg-surface-bg px-3 text-sm text-ink-primary placeholder:text-ink-secondary"
              />
            </div>

            <div className="rounded-xl border border-surface-border bg-surface-bg p-4 text-xs text-ink-secondary space-y-1.5">
              <p className="font-semibold text-ink-primary">What the scan reports:</p>
              <ul className="list-disc pl-4 space-y-1">
                <li>Likely crop &amp; disease/pest (or healthy confirmation)</li>
                <li>Confidence level &amp; visible leaf symptoms</li>
                <li>Immediate organic &amp; cultural management remedies</li>
                <li>Safe treatment class guidance (no invented numerical dosages)</li>
                <li>Prevention tips for the next crop cycle</li>
              </ul>
            </div>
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
                Scanning leaf…
              </>
            ) : (
              <>
                <Leaf className="h-4 w-4" aria-hidden="true" />
                Scan Leaf
              </>
            )}
          </button>

          {(file || cropName || result) && !loading && (
            <button
              type="button"
              onClick={() => {
                handleClear();
                setCropName("");
              }}
              className="inline-flex h-10 items-center gap-1.5 rounded-xl border border-surface-border px-3.5 text-sm font-medium text-ink-secondary transition-colors hover:text-ink-primary"
            >
              <RotateCcw className="h-4 w-4" aria-hidden="true" />
              Clear All
            </button>
          )}
        </div>
      </form>

      {apiError && (
        <ErrorState
          title="Crop disease scan failed"
          message={apiError}
          onRetry={file ? () => void runScan() : undefined}
        />
      )}

      {loading && <LoadingSkeleton lines={5} />}

      {!loading && result && (
        <section className="space-y-4 rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-surface-border pb-3">
            <div className="space-y-0.5">
              <h2 className="text-sm font-semibold text-ink-primary">
                Leaf Screening Result
              </h2>
              <p className="text-xs text-ink-secondary">
                {cropName.trim() ? `${cropName.trim()} · ` : ""}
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

          <p className="border-t border-surface-border pt-3 text-xs text-ink-secondary">
            Visual AI screening is informational only and not a laboratory diagnosis. Always confirm disease identification and follow registered product labels with your local agricultural officer or KVK before applying chemical treatments.
          </p>
        </section>
      )}
    </div>
  );
}
