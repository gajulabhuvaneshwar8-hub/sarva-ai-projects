import { useEffect, useId, useRef, useState, type DragEvent, type FormEvent } from "react";
import {
  AlertCircle,
  ArrowUp,
  FileText,
  Mic,
  MicOff,
  Paperclip,
  Square,
  X,
} from "lucide-react";
import { ALLOWED_UPLOAD_EXTENSIONS } from "../../data/navigation";
import { usePreferences } from "../../contexts/PreferencesContext";
import { useToast } from "../../contexts/ToastContext";
import { useVoiceInput } from "../../hooks/useVoiceInput";
import type { AttachedFileItem } from "../../types/app";
import { formatFileSize, validateSelectedFiles } from "../../utils/files";

interface ChatComposerProps {
  value?: string;
  onValueChange?: (val: string) => void;
  placeholder?: string;
  attachments: AttachedFileItem[];
  onAddAttachments: (files: AttachedFileItem[]) => void;
  onRemoveAttachment: (id: string) => void;
  onSubmit: (prompt: string) => void;
  isGenerating?: boolean;
  onStop?: () => void;
  size?: "large" | "compact";
  submitLabel?: string;
}

export function ChatComposer({
  value,
  onValueChange,
  placeholder = "Ask anything in English or Telugu — upload a document, image, or dataset…",
  attachments,
  onAddAttachments,
  onRemoveAttachment,
  onSubmit,
  isGenerating = false,
  onStop,
  size = "compact",
  submitLabel = "Send question",
}: ChatComposerProps) {
  const [internalText, setInternalText] = useState("");
  const [isDragging, setIsDragging] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const inputId = useId();
  const hintId = useId();

  const { language } = usePreferences();
  const { pushToast } = useToast();

  const text = value !== undefined ? value : internalText;
  const setText = (next: string) => {
    if (onValueChange) onValueChange(next);
    else setInternalText(next);
  };

  const voice = useVoiceInput({
    language,
    onTranscript: (transcript) => {
      const next = text.trim() ? `${text.trim()} ${transcript}` : transcript;
      setText(next);
      pushToast({
        title: "Voice captured",
        description: "Transcribed text was added to the input box.",
        variant: "success",
      });
      textareaRef.current?.focus();
    },
  });

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    const maxHeight = size === "large" ? 220 : 160;
    el.style.height = `${Math.min(el.scrollHeight, maxHeight)}px`;
  }, [text, size]);

  const handleFiles = (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    const { accepted, rejected } = validateSelectedFiles(fileList);
    if (accepted.length > 0) {
      onAddAttachments(accepted);
      pushToast({
        title: `${accepted.length} file${accepted.length > 1 ? "s" : ""} attached`,
        description: "Validated locally. Document RAG processing connects in Phase 6.",
        variant: "info",
      });
    }
    if (rejected.length > 0) {
      pushToast({
        title: `${rejected.length} file${rejected.length > 1 ? "s" : ""} rejected`,
        description: rejected.map((r) => `${r.name}: ${r.reason}`).join(" "),
        variant: "error",
      });
    }
  };

  const handleDrop = (event: DragEvent<HTMLFormElement>) => {
    event.preventDefault();
    setIsDragging(false);
    handleFiles(event.dataTransfer.files);
  };

  const canSubmit = text.trim().length > 0 && !isGenerating;

  const handleSubmit = (event?: FormEvent) => {
    event?.preventDefault();
    if (!canSubmit) return;
    const prompt = text.trim();
    onSubmit(prompt);
    setText("");
  };

  return (
    <form
      onSubmit={handleSubmit}
      onDragOver={(e) => {
        e.preventDefault();
        setIsDragging(true);
      }}
      onDragLeave={() => setIsDragging(false)}
      onDrop={handleDrop}
      className={`rounded-2xl border bg-white transition-colors dark:bg-zinc-900/90 ${
        isDragging
          ? "border-zinc-500 ring-2 ring-zinc-400/20 shadow-sm dark:border-zinc-400"
          : "border-zinc-200 shadow-sm hover:border-zinc-300 focus-within:border-zinc-400 focus-within:shadow-md dark:border-zinc-800 dark:shadow-none dark:hover:border-zinc-700 dark:focus-within:border-zinc-600"
      }`}
    >
      <label htmlFor={inputId} className="visually-hidden">
        Ask SarvaAI a question
      </label>

      {attachments.length > 0 && (
        <ul className="flex flex-wrap gap-2 border-b border-surface-border px-4 py-3" aria-label="Attached files">
          {attachments.map((file) => (
            <li
              key={file.id}
              className="flex items-center gap-2 rounded-lg border border-surface-border bg-surface-bg px-2.5 py-1.5 text-xs"
            >
              <FileText className="h-3.5 w-3.5 shrink-0 text-brand-primary" aria-hidden="true" />
              <span className="max-w-[180px] truncate font-medium text-ink-primary">
                {file.name}
              </span>
              <span className="text-ink-secondary">{formatFileSize(file.sizeBytes)}</span>
              <button
                type="button"
                onClick={() => onRemoveAttachment(file.id)}
                aria-label={`Remove ${file.name}`}
                className="rounded p-0.5 text-ink-secondary hover:bg-surface-subtle hover:text-ink-primary"
              >
                <X className="h-3 w-3" aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}

      <div className={size === "large" ? "p-4 pb-2" : "px-4 pt-3 pb-2"}>
        <textarea
          ref={textareaRef}
          id={inputId}
          rows={size === "large" ? 3 : 2}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              handleSubmit();
            }
          }}
          aria-describedby={hintId}
          placeholder={placeholder}
          className={`w-full resize-none bg-transparent text-ink-primary placeholder:text-ink-secondary focus:outline-none ${
            size === "large" ? "text-base leading-relaxed min-h-[84px]" : "text-sm leading-relaxed min-h-[48px]"
          }`}
        />
      </div>

      {voice.error && (
        <div
          role="alert"
          className="mx-4 mb-2 flex items-center justify-between gap-2 rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200"
        >
          <span className="flex items-center gap-1.5">
            <AlertCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            {voice.error}
          </span>
          <button
            type="button"
            onClick={voice.clearError}
            aria-label="Dismiss voice error"
            className="rounded p-0.5 hover:bg-amber-200/50"
          >
            <X className="h-3 w-3" aria-hidden="true" />
          </button>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-surface-border/70 px-3 py-2.5 sm:px-4">
        <div className="flex items-center gap-1.5">
          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept={ALLOWED_UPLOAD_EXTENSIONS.join(",")}
            className="sr-only"
            onChange={(e) => {
              handleFiles(e.target.files);
              e.target.value = "";
            }}
          />
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-surface-border bg-surface-bg px-3 text-xs font-medium text-ink-secondary hover:bg-surface-subtle hover:text-ink-primary transition-colors"
          >
            <Paperclip className="h-3.5 w-3.5" aria-hidden="true" />
            <span className="hidden sm:inline">Upload</span>
          </button>

          <button
            type="button"
            onClick={voice.toggleListening}
            aria-pressed={voice.isListening}
            aria-label={voice.isListening ? "Stop voice input" : "Start voice input"}
            className={`inline-flex h-9 items-center gap-1.5 rounded-lg border px-3 text-xs font-medium transition-colors ${
              voice.isListening
                ? "border-red-300 bg-red-50 text-red-700 dark:border-red-800 dark:bg-red-950/40 dark:text-red-300"
                : "border-surface-border bg-surface-bg text-ink-secondary hover:bg-surface-subtle hover:text-ink-primary"
            }`}
          >
            {voice.isListening ? (
              <>
                <MicOff className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Listening…</span>
              </>
            ) : (
              <>
                <Mic className="h-3.5 w-3.5" aria-hidden="true" />
                <span className="hidden sm:inline">Voice</span>
              </>
            )}
          </button>

          <span id={hintId} className="hidden md:inline-block pl-2 text-[11px] text-ink-secondary">
            {isDragging ? "Drop files to attach" : "Enter to send · Shift+Enter for new line"}
          </span>
        </div>

        <div className="flex items-center gap-2">
          <span className="rounded-md bg-surface-subtle px-2 py-1 text-[11px] font-medium text-ink-secondary">
            {language === "both" ? "EN + TE" : language === "te" ? "Telugu" : "English"}
          </span>

          {isGenerating && onStop ? (
            <button
              type="button"
              onClick={onStop}
              aria-label="Stop generating"
              className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-slate-800 px-3 text-xs font-semibold text-white hover:bg-slate-700 transition-colors"
            >
              <Square className="h-3 w-3 fill-current" aria-hidden="true" />
              Stop
            </button>
          ) : (
            <button
              type="submit"
              disabled={!canSubmit}
              aria-label={submitLabel}
              className="inline-flex h-9 w-9 items-center justify-center rounded-lg bg-brand-primary text-white shadow-sm hover:bg-brand-hover transition-colors disabled:cursor-not-allowed disabled:opacity-45"
            >
              <ArrowUp className="h-4 w-4" aria-hidden="true" />
            </button>
          )}
        </div>
      </div>
    </form>
  );
}
