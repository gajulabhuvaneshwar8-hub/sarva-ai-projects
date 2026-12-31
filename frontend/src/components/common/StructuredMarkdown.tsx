import { Check, Copy } from "lucide-react";
import { Fragment, useState, type ReactNode } from "react";
import { isSafeUrl } from "../../utils/url";

function renderInline(text: string): ReactNode[] {
  // Matches: **bold**, *italic*, `code`, or [label](url)
  const pattern = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*\n]+\*|\[[^\]]+\]\([^)]+\))/g;
  const parts: ReactNode[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let key = 0;

  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parts.push(<Fragment key={key++}>{text.slice(lastIndex, match.index)}</Fragment>);
    }
    const token = match[0];
    if (token.startsWith("**") && token.endsWith("**")) {
      parts.push(
        <strong key={key++} className="font-semibold text-ink-primary">
          {token.slice(2, -2)}
        </strong>
      );
    } else if (token.startsWith("`") && token.endsWith("`")) {
      parts.push(
        <code
          key={key++}
          className="rounded-md border border-surface-border bg-surface-subtle px-1.5 py-0.5 font-mono text-[0.85em] text-ink-primary"
        >
          {token.slice(1, -1)}
        </code>
      );
    } else if (token.startsWith("*") && token.endsWith("*")) {
      parts.push(
        <em key={key++} className="italic">
          {token.slice(1, -1)}
        </em>
      );
    } else if (token.startsWith("[")) {
      const linkMatch = token.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
      if (linkMatch && isSafeUrl(linkMatch[2].trim())) {
        parts.push(
          <a
            key={key++}
            href={linkMatch[2].trim()}
            target="_blank"
            rel="noreferrer noopener"
            className="text-brand-primary underline underline-offset-2 hover:text-brand-hover"
          >
            {linkMatch[1]}
          </a>
        );
      } else {
        parts.push(<Fragment key={key++}>{token}</Fragment>);
      }
    }
    lastIndex = pattern.lastIndex;
  }

  if (lastIndex < text.length) {
    parts.push(<Fragment key={key++}>{text.slice(lastIndex)}</Fragment>);
  }
  return parts;
}

function CodeBlock({ language, code }: { language: string; code: string }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = () => {
    if (!navigator.clipboard) return;
    void navigator.clipboard.writeText(code);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  };

  return (
    <div className="my-3 overflow-hidden rounded-xl border border-slate-700/60 bg-slate-950 text-slate-100">
      <div className="flex items-center justify-between border-b border-slate-800 bg-slate-900 px-3.5 py-1.5 text-[11px] text-slate-300">
        <span className="font-mono uppercase tracking-wide">{language || "code"}</span>
        <button
          type="button"
          onClick={handleCopy}
          aria-label="Copy code block"
          className="inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] text-slate-300 hover:bg-slate-800 hover:text-white"
        >
          {copied ? (
            <>
              <Check className="h-3 w-3 text-emerald-400" aria-hidden="true" />
              Copied
            </>
          ) : (
            <>
              <Copy className="h-3 w-3" aria-hidden="true" />
              Copy
            </>
          )}
        </button>
      </div>
      <pre className="overflow-x-auto p-3.5 text-xs leading-relaxed font-mono">
        <code>{code}</code>
      </pre>
    </div>
  );
}

interface StructuredMarkdownProps {
  content: string;
  compact?: boolean;
}

/**
 * XSS-safe React renderer for structured AI responses: headings, bullet/numbered lists,
 * blockquotes, inline formatting, and fenced code blocks without dangerouslySetInnerHTML.
 */
export function StructuredMarkdown({ content, compact = false }: StructuredMarkdownProps) {
  const textSize = compact ? "text-xs leading-relaxed" : "text-sm leading-relaxed";
  const segments = content.split(/(```[\w+-]*\r?\n[\s\S]*?```)/g);
  const elements: ReactNode[] = [];
  let blockKey = 0;

  for (const segment of segments) {
    if (!segment) continue;

    if (segment.startsWith("```") && segment.endsWith("```")) {
      const fenceMatch = segment.match(/^```([\w+-]*)\r?\n([\s\S]*?)```$/);
      if (fenceMatch) {
        elements.push(
          <CodeBlock
            key={`code-${blockKey++}`}
            language={fenceMatch[1].trim()}
            code={fenceMatch[2].replace(/\n$/, "")}
          />
        );
        continue;
      }
    }

    const lines = segment.split(/\r?\n/);
    let idx = 0;

    while (idx < lines.length) {
      const raw = lines[idx];
      const trimmed = raw.trim();

      if (!trimmed) {
        idx++;
        continue;
      }

      if (/^---+$/.test(trimmed)) {
        elements.push(
          <hr key={`hr-${blockKey++}`} className="my-3 border-surface-border" />
        );
        idx++;
        continue;
      }

      const headingMatch = trimmed.match(/^(#{1,4})\s+(.*)$/);
      if (headingMatch) {
        const level = headingMatch[1].length;
        const label = headingMatch[2].trim();
        if (level <= 2) {
          elements.push(
            <h3
              key={`h-${blockKey++}`}
              className="mt-4 mb-1.5 text-base font-bold text-ink-primary first:mt-0"
            >
              {renderInline(label)}
            </h3>
          );
        } else {
          elements.push(
            <h4
              key={`h-${blockKey++}`}
              className="mt-3 mb-1 text-sm font-semibold text-ink-primary first:mt-0"
            >
              {renderInline(label)}
            </h4>
          );
        }
        idx++;
        continue;
      }

      if (/^>\s?/.test(trimmed)) {
        const quoteLines: string[] = [];
        while (idx < lines.length && /^>\s?/.test(lines[idx].trim())) {
          quoteLines.push(lines[idx].trim().replace(/^>\s?/, ""));
          idx++;
        }
        elements.push(
          <blockquote
            key={`q-${blockKey++}`}
            className={`my-2 border-l-2 border-brand-primary bg-surface-bg px-3 py-2 text-ink-secondary italic rounded-r-lg ${textSize}`}
          >
            {quoteLines.map((qLine, qi) => (
              <p key={qi} className={qi > 0 ? "mt-1" : undefined}>
                {renderInline(qLine)}
              </p>
            ))}
          </blockquote>
        );
        continue;
      }

      if (/^[-*•]\s+/.test(trimmed)) {
        const items: string[] = [];
        while (idx < lines.length && /^[-*•]\s+/.test(lines[idx].trim())) {
          items.push(lines[idx].trim().replace(/^[-*•]\s+/, ""));
          idx++;
        }
        elements.push(
          <ul
            key={`ul-${blockKey++}`}
            className={`my-2 list-disc space-y-1 pl-5 text-ink-primary ${textSize}`}
          >
            {items.map((item, li) => (
              <li key={li}>{renderInline(item)}</li>
            ))}
          </ul>
        );
        continue;
      }

      if (/^\d+[.)]\s+/.test(trimmed)) {
        const items: string[] = [];
        while (idx < lines.length && /^\d+[.)]\s+/.test(lines[idx].trim())) {
          items.push(lines[idx].trim().replace(/^\d+[.)]\s+/, ""));
          idx++;
        }
        elements.push(
          <ol
            key={`ol-${blockKey++}`}
            className={`my-2 list-decimal space-y-1 pl-5 text-ink-primary ${textSize}`}
          >
            {items.map((item, li) => (
              <li key={li}>{renderInline(item)}</li>
            ))}
          </ol>
        );
        continue;
      }

      // Paragraph: group consecutive plain lines
      const paraLines: string[] = [];
      while (idx < lines.length) {
        const nextTrim = lines[idx].trim();
        if (
          !nextTrim ||
          /^---+$/.test(nextTrim) ||
          /^#{1,4}\s+/.test(nextTrim) ||
          /^>\s?/.test(nextTrim) ||
          /^[-*•]\s+/.test(nextTrim) ||
          /^\d+[.)]\s+/.test(nextTrim)
        ) {
          break;
        }
        paraLines.push(lines[idx]);
        idx++;
      }
      elements.push(
        <p key={`p-${blockKey++}`} className={`my-1.5 whitespace-pre-wrap ${compact ? "text-ink-secondary" : "text-ink-primary"} ${textSize}`}>
          {renderInline(paraLines.join("\n"))}
        </p>
      );
    }
  }

  return <div className="space-y-0.5 break-words">{elements}</div>;
}
