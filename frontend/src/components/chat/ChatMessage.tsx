import {
  Bookmark,
  Check,
  Copy,
  ExternalLink,
  FileText,
  Info,
  RotateCcw,
  ThumbsDown,
  ThumbsUp,
  Volume2,
} from "lucide-react";
import { useState } from "react";
import type { ChatMessageData, LanguagePreference } from "../../types/app";
import { formatFileSize } from "../../utils/files";

interface ChatMessageProps {
  message: ChatMessageData;
  languagePreference?: LanguagePreference;
  onCopy?: (text: string) => void;
  onSave?: (messageId: string) => void;
  onRegenerate?: (messageId: string) => void;
  onFeedback?: (messageId: string, feedback: "helpful" | "unhelpful") => void;
  onSpeak?: (text: string, lang: "en-IN" | "te-IN") => void;
}

export function ChatMessage({
  message,
  languagePreference = "both",
  onCopy,
  onSave,
  onRegenerate,
  onFeedback,
  onSpeak,
}: ChatMessageProps) {
  const [copied, setCopied] = useState(false);

  const handleCopy = (text: string) => {
    if (onCopy) {
      onCopy(text);
    } else if (navigator.clipboard) {
      void navigator.clipboard.writeText(text);
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1800);
  };

  if (message.role === "user") {
    return (
      <article className="flex justify-end" aria-label="Your message">
        <div className="max-w-[85%] rounded-2xl rounded-br-md bg-brand-primary px-4 py-3 text-sm leading-relaxed text-white shadow-sm sm:max-w-[75%]">
          <p className="whitespace-pre-wrap break-words">{message.content}</p>
          {message.attachments && message.attachments.length > 0 && (
            <ul className="mt-2.5 flex flex-wrap gap-1.5" aria-label="Attached files">
              {message.attachments.map((file, idx) => (
                <li
                  key={`${file.name}-${idx}`}
                  className="inline-flex items-center gap-1.5 rounded-md bg-white/15 px-2 py-1 text-xs"
                >
                  <FileText className="h-3 w-3 shrink-0" aria-hidden="true" />
                  <span className="max-w-[160px] truncate">{file.name}</span>
                  <span className="opacity-80">{formatFileSize(file.sizeBytes)}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </article>
    );
  }

  if (message.role === "system_notice") {
    return (
      <article
        aria-label="System notice"
        className="flex justify-start"
      >
        <div className="max-w-2xl rounded-2xl rounded-bl-md border border-blue-200 bg-brand-soft p-4 text-sm text-ink-primary dark:border-blue-900/50">
          <div className="flex items-start gap-2.5">
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-brand-primary" aria-hidden="true" />
            <div className="min-w-0 flex-1 space-y-1">
              {message.statusNote && (
                <p className="text-xs font-semibold uppercase tracking-wider text-brand-primary">
                  {message.statusNote}
                </p>
              )}
              <p className="leading-relaxed text-ink-secondary">{message.content}</p>
            </div>
          </div>
        </div>
      </article>
    );
  }

  // Reusable streaming-ready assistant response card (rendered strictly for real backend responses in Phase 4+)
  const showEnglish =
    (languagePreference === "both" || languagePreference === "en") &&
    Boolean(message.sections?.english);
  const showTelugu =
    (languagePreference === "both" || languagePreference === "te") &&
    Boolean(message.sections?.telugu);
  const showAdditional = Boolean(message.sections?.additional);
  const plainText = [
    message.sections?.english,
    message.sections?.telugu,
    message.sections?.additional,
    message.content,
  ]
    .filter(Boolean)
    .join("\n\n");

  return (
    <article
      aria-label="SarvaAI response"
      aria-busy={message.isStreaming || undefined}
      className="rounded-2xl border border-surface-border bg-surface-card p-5 shadow-sm space-y-4"
    >
      {message.domain && (
        <span className="inline-flex items-center rounded-full bg-brand-soft px-2.5 py-0.5 text-[11px] font-semibold text-brand-primary">
          {message.domain}
        </span>
      )}

      {showEnglish && (
        <section className="space-y-1.5">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-ink-secondary">
              Section 1 · Simple English
            </h3>
            {onSpeak && message.sections?.english && (
              <button
                type="button"
                onClick={() => onSpeak(message.sections!.english!, "en-IN")}
                aria-label="Read English explanation aloud"
                className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs text-ink-secondary hover:bg-surface-subtle hover:text-ink-primary"
              >
                <Volume2 className="h-3.5 w-3.5" aria-hidden="true" />
                Listen
              </button>
            )}
          </div>
          <p className="whitespace-pre-wrap text-sm leading-relaxed text-ink-primary">
            {message.sections?.english}
            {message.isStreaming && <span className="streaming-cursor" aria-hidden="true" />}
          </p>
        </section>
      )}

      {showTelugu && (
        <section
          lang="te"
          className="space-y-1.5 border-t border-surface-border pt-4"
        >
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-ink-secondary" lang="en">
              Section 2 · Simple Telugu
            </h3>
            {onSpeak && message.sections?.telugu && (
              <button
                type="button"
                onClick={() => onSpeak(message.sections!.telugu!, "te-IN")}
                aria-label="Read Telugu explanation aloud"
                lang="en"
                className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs text-ink-secondary hover:bg-surface-subtle hover:text-ink-primary"
              >
                <Volume2 className="h-3.5 w-3.5" aria-hidden="true" />
                Listen
              </button>
            )}
          </div>
          <p className="whitespace-pre-wrap text-sm text-ink-primary">
            {message.sections?.telugu}
            {message.isStreaming && !showEnglish && (
              <span className="streaming-cursor" aria-hidden="true" />
            )}
          </p>
        </section>
      )}

      {!showEnglish && !showTelugu && message.content && (
        <p className="whitespace-pre-wrap text-sm leading-relaxed text-ink-primary">
          {message.content}
          {message.isStreaming && <span className="streaming-cursor" aria-hidden="true" />}
        </p>
      )}

      {showAdditional && (
        <section className="space-y-1.5 rounded-xl bg-surface-bg p-3.5 border border-surface-border">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-ink-secondary">
            Section 3 · Additional Information
          </h3>
          <p className="whitespace-pre-wrap text-xs leading-relaxed text-ink-secondary">
            {message.sections?.additional}
          </p>
        </section>
      )}

      {message.citations && message.citations.length > 0 && (
        <section className="space-y-2 border-t border-surface-border pt-3">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-ink-secondary">
            Sources &amp; Citations
          </h3>
          <ul className="flex flex-wrap gap-2">
            {message.citations.map((cite, idx) => (
              <li key={`${cite.title}-${idx}`}>
                {cite.url ? (
                  <a
                    href={cite.url}
                    target="_blank"
                    rel="noreferrer noopener"
                    className="inline-flex items-center gap-1.5 rounded-lg border border-surface-border bg-surface-bg px-2.5 py-1 text-xs font-medium text-brand-primary hover:bg-brand-soft"
                  >
                    <span className="max-w-[200px] truncate">{cite.title}</span>
                    <ExternalLink className="h-3 w-3 shrink-0" aria-hidden="true" />
                  </a>
                ) : (
                  <span className="inline-flex items-center gap-1.5 rounded-lg border border-surface-border bg-surface-bg px-2.5 py-1 text-xs text-ink-secondary">
                    <FileText className="h-3 w-3 shrink-0" aria-hidden="true" />
                    {cite.documentName ?? cite.title}
                    {cite.pageNumber !== undefined && ` · p. ${cite.pageNumber}`}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      {!message.isStreaming && (
        <div className="flex flex-wrap items-center gap-1 border-t border-surface-border pt-3">
          <button
            type="button"
            onClick={() => handleCopy(plainText)}
            aria-label="Copy response"
            className="inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-xs font-medium text-ink-secondary hover:bg-surface-subtle hover:text-ink-primary"
          >
            {copied ? (
              <Check className="h-3.5 w-3.5 text-emerald-600" aria-hidden="true" />
            ) : (
              <Copy className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            {copied ? "Copied" : "Copy"}
          </button>

          {onSave && (
            <button
              type="button"
              onClick={() => onSave(message.id)}
              aria-pressed={Boolean(message.isSaved)}
              className="inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-xs font-medium text-ink-secondary hover:bg-surface-subtle hover:text-ink-primary"
            >
              <Bookmark className="h-3.5 w-3.5" aria-hidden="true" />
              {message.isSaved ? "Saved" : "Save"}
            </button>
          )}

          {onRegenerate && (
            <button
              type="button"
              onClick={() => onRegenerate(message.id)}
              className="inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-xs font-medium text-ink-secondary hover:bg-surface-subtle hover:text-ink-primary"
            >
              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
              Regenerate
            </button>
          )}

          {onFeedback && (
            <div className="ml-auto flex items-center gap-1">
              <button
                type="button"
                aria-label="Mark response helpful"
                aria-pressed={message.feedback === "helpful"}
                onClick={() => onFeedback(message.id, "helpful")}
                className={`rounded-lg p-1.5 ${
                  message.feedback === "helpful"
                    ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-400"
                    : "text-ink-secondary hover:bg-surface-subtle hover:text-ink-primary"
                }`}
              >
                <ThumbsUp className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
              <button
                type="button"
                aria-label="Mark response unhelpful"
                aria-pressed={message.feedback === "unhelpful"}
                onClick={() => onFeedback(message.id, "unhelpful")}
                className={`rounded-lg p-1.5 ${
                  message.feedback === "unhelpful"
                    ? "bg-red-50 text-red-700 dark:bg-red-950/40 dark:text-red-400"
                    : "text-ink-secondary hover:bg-surface-subtle hover:text-ink-primary"
                }`}
              >
                <ThumbsDown className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          )}
        </div>
      )}
    </article>
  );
}
