import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import {
  Check,
  Copy,
  Loader2,
  Mic,
  RotateCcw,
  Sparkles,
  Square,
  Trash2,
  Upload,
  Volume2,
  VolumeX,
} from "lucide-react";
import { useAuth } from "../contexts/AuthContext";
import { usePreferences } from "../contexts/PreferencesContext";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import { fetchVoiceStatus, processVoiceAudioApi } from "../services/api";
import type {
  VoiceMode,
  VoiceProcessResponse,
  VoiceStatusResponse,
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

const ALLOWED_EXTENSIONS = [".wav", ".mp3", ".webm", ".ogg", ".m4a"];
const ALLOWED_MIME_TYPES = new Set([
  "audio/wav",
  "audio/x-wav",
  "audio/wave",
  "audio/mpeg",
  "audio/mp3",
  "audio/webm",
  "video/webm",
  "audio/ogg",
  "application/ogg",
  "audio/mp4",
  "audio/x-m4a",
  "audio/m4a",
  "audio/aac",
]);
const DEFAULT_MAX_SIZE_MB = 10;

const VOICE_MODE_OPTIONS: Array<{
  id: VoiceMode;
  label: string;
  description: string;
}> = [
  {
    id: "respond",
    label: "Transcribe & Respond",
    description: "Transcribe your speech and get a bilingual AI answer.",
  },
  {
    id: "transcribe",
    label: "Transcribe Only",
    description: "Faithful speech-to-text transcription with a clean summary.",
  },
];

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatDuration(totalSeconds: number): string {
  const mins = Math.floor(totalSeconds / 60);
  const secs = totalSeconds % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

export default function Voice() {
  useDocumentTitle("Voice Assistant");
  const { accessToken } = useAuth();
  const { language, setLanguage } = usePreferences();

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<number | null>(null);

  const [status, setStatus] = useState<VoiceStatusResponse | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [mode, setMode] = useState<VoiceMode>("respond");
  const [prompt, setPrompt] = useState("");
  const [result, setResult] = useState<VoiceProcessResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [isRecording, setIsRecording] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [apiError, setApiError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [isSpeaking, setIsSpeaking] = useState(false);

  const stopTracks = () => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }
  };

  const stopTimer = () => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
  };

  const stopSpeaking = () => {
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    setIsSpeaking(false);
  };

  useEffect(() => {
    fetchVoiceStatus()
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

  useEffect(() => {
    return () => {
      stopTimer();
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== "inactive") {
        mediaRecorderRef.current.stop();
      }
      stopTracks();
      stopSpeaking();
    };
  }, []);

  const maxSizeMb = status?.max_audio_size_mb ?? DEFAULT_MAX_SIZE_MB;
  const maxBytes = maxSizeMb * 1024 * 1024;

  const setSelectedAudio = (nextFile: File) => {
    setValidationError(null);
    setApiError(null);
    setResult(null);
    stopSpeaking();
    setFile(nextFile);
    setPreviewUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return URL.createObjectURL(nextFile);
    });
  };

  const clearSelection = () => {
    stopSpeaking();
    setFile(null);
    setPreviewUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return null;
    });
    setValidationError(null);
    setResult(null);
    setRecordSeconds(0);
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  };

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    const selected = event.target.files?.[0];
    if (!selected) return;

    const lowerName = selected.name.toLowerCase();
    const hasAllowedExt = ALLOWED_EXTENSIONS.some((ext) => lowerName.endsWith(ext));
    const normalizedType = selected.type.split(";", 1)[0].trim().toLowerCase();
    const hasAllowedMime = !normalizedType || ALLOWED_MIME_TYPES.has(normalizedType);

    if (!hasAllowedExt || !hasAllowedMime) {
      clearSelection();
      setValidationError(
        `Unsupported audio format. Please select a ${ALLOWED_EXTENSIONS.join(", ")} file.`
      );
      return;
    }

    if (selected.size === 0) {
      clearSelection();
      setValidationError("The selected audio file is empty.");
      return;
    }

    if (selected.size > maxBytes) {
      clearSelection();
      setValidationError(`Audio file exceeds the maximum allowed size of ${maxSizeMb} MB.`);
      return;
    }

    setSelectedAudio(selected);
  };

  const handleStartRecording = async () => {
    setValidationError(null);
    setApiError(null);

    if (
      typeof navigator === "undefined" ||
      !navigator.mediaDevices ||
      !navigator.mediaDevices.getUserMedia ||
      typeof MediaRecorder === "undefined"
    ) {
      setValidationError(
        "Microphone recording is not supported in this browser. Please upload an audio file instead."
      );
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      chunksRef.current = [];

      const preferredMime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
        ? "audio/webm;codecs=opus"
        : MediaRecorder.isTypeSupported("audio/webm")
          ? "audio/webm"
          : MediaRecorder.isTypeSupported("audio/ogg;codecs=opus")
            ? "audio/ogg;codecs=opus"
            : "";

      const recorder = preferredMime
        ? new MediaRecorder(stream, { mimeType: preferredMime })
        : new MediaRecorder(stream);

      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) {
          chunksRef.current.push(event.data);
        }
      };

      recorder.onstop = () => {
        stopTimer();
        stopTracks();
        setIsRecording(false);
        const rawMime = (recorder.mimeType || preferredMime || "audio/webm")
          .split(";", 1)[0]
          .trim()
          .toLowerCase();
        const ext = rawMime.includes("ogg")
          ? ".ogg"
          : rawMime.includes("mp4")
            ? ".m4a"
            : rawMime.includes("wav")
              ? ".wav"
              : ".webm";
        const blob = new Blob(chunksRef.current, { type: rawMime });
        if (blob.size === 0) {
          setValidationError("No audio was captured. Please try recording again.");
          return;
        }
        if (blob.size > maxBytes) {
          setValidationError(
            `Recorded audio exceeds the maximum allowed size of ${maxSizeMb} MB.`
          );
          return;
        }
        const recordedFile = new File([blob], `recording-${Date.now()}${ext}`, {
          type: rawMime,
        });
        setSelectedAudio(recordedFile);
      };

      mediaRecorderRef.current = recorder;
      setRecordSeconds(0);
      setIsRecording(true);
      recorder.start();
      timerRef.current = window.setInterval(() => {
        setRecordSeconds((prev) => prev + 1);
      }, 1000);
    } catch (err) {
      stopTracks();
      setIsRecording(false);
      if (err instanceof DOMException && err.name === "NotAllowedError") {
        setValidationError(
          "Microphone permission was denied. Allow microphone access or upload an audio file."
        );
      } else {
        setValidationError(
          "Unable to access your microphone. Please check your device or upload an audio file."
        );
      }
    }
  };

  const handleStopRecording = () => {
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== "inactive") {
      mediaRecorderRef.current.stop();
    } else {
      stopTimer();
      stopTracks();
      setIsRecording(false);
    }
  };

  const runProcess = async () => {
    if (!file) {
      setValidationError("Please record or upload an audio file before submitting.");
      return;
    }
    if (!accessToken) {
      setApiError("Please sign in to process voice audio.");
      return;
    }

    setValidationError(null);
    setApiError(null);
    stopSpeaking();
    setLoading(true);
    try {
      const data = await processVoiceAudioApi(accessToken, {
        file,
        mode,
        language_preference: language,
        prompt: prompt.trim() || undefined,
      });
      setResult(data);
    } catch (err) {
      setResult(null);
      setApiError(
        err instanceof Error ? err.message : "Voice processing failed. Please try again."
      );
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    void runProcess();
  };

  const handleCopy = () => {
    if (!result || !navigator.clipboard) return;
    const parts: string[] = [];
    if (result.transcript) parts.push(`TRANSCRIPT\n${result.transcript}`);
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

  const handleListenToggle = () => {
    if (!result) return;
    if (isSpeaking) {
      stopSpeaking();
      return;
    }
    if (typeof window === "undefined" || !("speechSynthesis" in window)) {
      setValidationError("Text-to-speech playback is not supported in this browser.");
      return;
    }

    const activeLang = result.language_preference ?? language;
    const spokenText =
      activeLang === "te" && result.sections.telugu
        ? result.sections.telugu
        : result.sections.english || result.sections.telugu || result.plain_text || result.transcript;
    if (!spokenText.trim()) return;

    const utterance = new SpeechSynthesisUtterance(spokenText);
    utterance.lang = activeLang === "te" ? "te-IN" : "en-IN";
    const voices = window.speechSynthesis.getVoices();
    const preferredVoice = voices.find((v) =>
      v.lang.toLowerCase().startsWith(activeLang === "te" ? "te" : "en")
    );
    if (preferredVoice) utterance.voice = preferredVoice;
    utterance.onend = () => setIsSpeaking(false);
    utterance.onerror = () => setIsSpeaking(false);

    window.speechSynthesis.cancel();
    setIsSpeaking(true);
    window.speechSynthesis.speak(utterance);
  };

  const activeLang = result?.language_preference ?? language;
  const showEnglish =
    Boolean(result?.sections.english) && (activeLang === "both" || activeLang === "en");
  const showTelugu =
    Boolean(result?.sections.telugu) && (activeLang === "both" || activeLang === "te");
  const showAdditional = Boolean(result?.sections.additional);
  const showFallback = Boolean(
    result && !result.transcript && !showEnglish && !showTelugu && result.plain_text
  );

  return (
    <div className="space-y-6 pb-8">
      <ModuleHeader
        icon={Mic}
        title="Voice Assistant"
        teluguTitle="వాయిస్ సహాయకుడు"
        badge={status?.configured ? `Live · ${status.provider}` : "Setup required"}
        subtitle="Record from your microphone or upload audio for bilingual transcription and AI answers in English and Telugu."
      />

      {status && !status.configured && (
        <StatusBanner
          tone="warning"
          title="Voice provider not configured"
          description={
            status.missing_env_vars.length > 0
              ? `Configure ${status.missing_env_vars.join(", ")} in backend/.env to enable live voice transcription and responses. Audio is processed in memory and never stored permanently.`
              : "Voice processing is not currently configured on the server. Audio is processed in memory and never stored permanently."
          }
        />
      )}

      <form
        onSubmit={handleSubmit}
        className="space-y-5 rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm"
      >
        <div className="grid gap-5 lg:grid-cols-[1.1fr_1fr]">
          <div className="space-y-4">
            <div className="rounded-xl border border-surface-border bg-surface-bg p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                  Microphone Recording
                </span>
                {isRecording && (
                  <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-red-600 dark:text-red-400">
                    <span className="h-2 w-2 rounded-full bg-red-600 animate-pulse" />
                    Recording {formatDuration(recordSeconds)}
                  </span>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {!isRecording ? (
                  <button
                    type="button"
                    onClick={() => void handleStartRecording()}
                    disabled={loading}
                    className="inline-flex items-center gap-2 rounded-xl border border-brand-primary bg-brand-soft px-4 py-2 text-sm font-semibold text-brand-primary transition-colors hover:bg-brand-primary hover:text-white disabled:opacity-60"
                  >
                    <Mic className="h-4 w-4" aria-hidden="true" />
                    Start Recording
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={handleStopRecording}
                    className="inline-flex items-center gap-2 rounded-xl bg-red-600 px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-red-700"
                  >
                    <Square className="h-4 w-4" aria-hidden="true" />
                    Stop Recording ({formatDuration(recordSeconds)})
                  </button>
                )}
              </div>
            </div>

            <div className="space-y-2">
              <label
                htmlFor="voice-file-input"
                className="block text-xs font-semibold uppercase tracking-wider text-ink-secondary"
              >
                Audio Upload (WAV, MP3, WebM, OGG, M4A · max {maxSizeMb} MB)
              </label>

              <label
                htmlFor="voice-file-input"
                className="flex min-h-[112px] cursor-pointer flex-col items-center justify-center gap-1.5 rounded-xl border-2 border-dashed border-surface-border bg-surface-bg p-4 text-center transition-colors hover:border-brand-primary hover:bg-brand-soft/40"
              >
                <Upload className="h-5 w-5 text-brand-primary" aria-hidden="true" />
                <p className="text-sm font-medium text-ink-primary">
                  Click to upload an audio file
                </p>
                <p className="text-xs text-ink-secondary">
                  Supported: WAV, MP3, WebM, OGG, M4A · Processed securely in memory
                </p>
              </label>

              <input
                ref={fileInputRef}
                id="voice-file-input"
                type="file"
                accept=".wav,.mp3,.webm,.ogg,.m4a,audio/wav,audio/mpeg,audio/webm,audio/ogg,audio/mp4"
                onChange={handleFileChange}
                className="visually-hidden"
              />
            </div>

            {previewUrl && file && (
              <div className="space-y-2 rounded-xl border border-surface-border bg-surface-bg p-3">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-secondary">
                  <span className="truncate font-medium text-ink-primary">
                    {file.name} ({formatBytes(file.size)})
                  </span>
                  <button
                    type="button"
                    onClick={clearSelection}
                    className="inline-flex items-center gap-1 rounded-lg border border-surface-border px-2.5 py-1 text-xs font-medium text-red-600 transition-colors hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-950/30"
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    Remove
                  </button>
                </div>
                <audio controls src={previewUrl} className="w-full" />
              </div>
            )}
          </div>

          <div className="space-y-4">
            <fieldset>
              <legend className="mb-2 text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                Processing Mode
              </legend>
              <div className="grid gap-2">
                {VOICE_MODE_OPTIONS.map((option) => {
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

            <div>
              <label
                htmlFor="voice-prompt"
                className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-ink-secondary"
              >
                Optional Focus Prompt
              </label>
              <textarea
                id="voice-prompt"
                rows={2}
                maxLength={1000}
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder="Optional: e.g., Answer briefly for a 2-mark exam question…"
                className="w-full rounded-xl border border-surface-border bg-surface-bg px-3.5 py-2.5 text-sm text-ink-primary placeholder:text-ink-secondary"
              />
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
            disabled={loading || isRecording || !file}
            className="inline-flex items-center gap-2 rounded-xl bg-brand-primary px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-brand-hover disabled:cursor-not-allowed disabled:opacity-60"
          >
            {loading ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                Processing audio…
              </>
            ) : (
              <>
                <Sparkles className="h-4 w-4" aria-hidden="true" />
                {mode === "transcribe" ? "Transcribe Audio" : "Transcribe & Respond"}
              </>
            )}
          </button>

          {(file || prompt || result) && !loading && !isRecording && (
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
          title="Voice processing failed"
          message={apiError}
          onRetry={file ? () => void runProcess() : undefined}
        />
      )}

      {loading && <LoadingSkeleton lines={5} />}

      {!loading && !apiError && !result && (
        <EmptyState
          icon={Mic}
          title="Record or upload audio to begin"
          description="Speak a question in English or Telugu, or upload a voice note above for transcription and structured answers."
        />
      )}

      {!loading && result && (
        <section className="space-y-4 rounded-2xl border border-surface-border bg-surface-card p-6 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-surface-border pb-3">
            <div className="space-y-0.5">
              <h2 className="text-sm font-semibold text-ink-primary">
                Voice Result
              </h2>
              <p className="text-xs text-ink-secondary">
                {VOICE_MODE_OPTIONS.find((m) => m.id === result.mode)?.label ?? result.mode} ·{" "}
                {result.model} · {result.latency_ms} ms
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={handleListenToggle}
                className="inline-flex items-center gap-1.5 rounded-lg border border-surface-border px-3 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:text-ink-primary"
              >
                {isSpeaking ? (
                  <>
                    <VolumeX className="h-3.5 w-3.5 text-brand-primary" aria-hidden="true" />
                    Stop
                  </>
                ) : (
                  <>
                    <Volume2 className="h-3.5 w-3.5" aria-hidden="true" />
                    Listen
                  </>
                )}
              </button>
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
          </div>

          {result.transcript && (
            <div className="rounded-xl border border-surface-border bg-surface-subtle p-4">
              <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                Transcript
              </h3>
              <p className="whitespace-pre-wrap text-sm text-ink-primary">
                {result.transcript}
              </p>
            </div>
          )}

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
